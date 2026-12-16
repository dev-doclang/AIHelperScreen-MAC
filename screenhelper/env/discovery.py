"""Tự động dò môi trường máy macOS (Apple Silicon, macOS 14+) bằng quyền user thường (100% chỉ đọc, không sudo).

Kết quả được cache 10 phút để các lượt hỏi liên tiếp phản hồi tức thì.
Các hàm parser được tách thuần Python để kiểm thử độc lập trên mọi hệ điều hành.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import locale
import logging
import os
from pathlib import Path
import platform
import plistlib
import re
import socket
import subprocess
import sys
import threading
import time
from typing import Any

log = logging.getLogger(__name__)

MACOS_CODENAMES: dict[int, str] = {
    13: "Ventura",
    14: "Sonoma",
    15: "Sequoia",
    16: "Tahoe",
    26: "Tahoe",
}

VPN_SIGNATURES: list[dict[str, Any]] = [
    {
        "name": "FortiClient",
        "apps": ["FortiClient.app", "FortiClientVPN.app"],
        "processes": ["forticlient", "fctservctl", "fortitray", "epctrl"],
    },
    {
        "name": "Cisco Secure Client / AnyConnect",
        "apps": ["Cisco Secure Client.app", "Cisco AnyConnect Secure Mobility Client.app"],
        "processes": ["vpnagentd", "cisco secure client", "anyconnect"],
    },
    {
        "name": "Palo Alto GlobalProtect",
        "apps": ["GlobalProtect.app"],
        "processes": ["globalprotect", "pangps", "pangpa"],
    },
    {
        "name": "WireGuard",
        "apps": ["WireGuard.app"],
        "processes": ["wireguard-go", "wireguard"],
    },
    {
        "name": "Tailscale",
        "apps": ["Tailscale.app"],
        "processes": ["tailscaled", "tailscale", "ipnextension"],
    },
    {
        "name": "NetBird",
        "apps": ["NetBird.app"],
        "processes": ["netbird", "netbird-ui"],
    },
    {
        "name": "OpenVPN Connect / Tunnelblick",
        "apps": ["OpenVPN Connect.app", "Tunnelblick.app"],
        "processes": ["openvpn", "tunnelblick", "ovpnagent"],
    },
    {
        "name": "Cloudflare WARP",
        "apps": ["Cloudflare WARP.app"],
        "processes": ["cloudflare warp", "warp-svc"],
    },
]

VIRTUAL_PRINTER_PATTERNS = re.compile(
    r"pdf|fax|onenote|save as pdf|adobe pdf",
    re.IGNORECASE,
)
IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
GENERIC_DNS_SUFFIXES = {
    "lan",
    "local",
    "home",
    "home.arpa",
    "localdomain",
    "dlink",
    "dlinkrouter",
    "tplink",
    "tplinkwifi.net",
    "asus",
    "router",
    "belkin",
}


@dataclass
class OsInfo:
    version: str = "macos15"       # vd: "macos14", "macos15", "macos26"
    product_version: str = ""      # vd: "15.3.1"
    build: str = ""                # vd: "24D70"
    codename: str = ""             # vd: "Sequoia"
    arch: str = "arm64"
    chip: str = "Apple Silicon"
    ram_gb: float = 0.0
    computer_name: str = ""
    ui_language: str = ""

    @property
    def friendly_name(self) -> str:
        parts = ["macOS"]
        if self.codename:
            parts.append(self.codename)
        if self.product_version:
            parts.append(self.product_version)
        extra: list[str] = []
        if self.build:
            extra.append(f"build {self.build}")
        if self.chip:
            extra.append(self.chip)
        if extra:
            parts.append(f"({', '.join(extra)})")
        return " ".join(parts)


@dataclass
class OfficeInfo:
    installed: bool = False
    version: str = ""
    apps_installed: list[str] = field(default_factory=list)
    install_type: str = ""           # "app_bundle" | ""
    license_status: str = "unknown"  # licensed | m365_signed_in | unlicensed | unknown
    activation_type: str = "unknown" # volume_serializer | m365 | unknown
    raw_summary: str = ""


@dataclass
class VpnInfo:
    installed_clients: list[str] = field(default_factory=list)
    running_clients: list[str] = field(default_factory=list)
    active_adapters: list[str] = field(default_factory=list)
    macos_profiles: list[str] = field(default_factory=list)
    connected: bool = False


@dataclass
class PrinterInfo:
    name: str
    is_default: bool = False
    device_uri: str = ""
    port_kind: str = "other"  # airprint_ipp | network_socket | smb | usb | virtual | other
    status: str = "idle"
    work_offline: bool = False
    queued_jobs: int = 0


@dataclass
class NetInfo:
    connected: bool = False
    connection_types: list[str] = field(default_factory=list)  # Wi-Fi, Ethernet
    ipv4: list[str] = field(default_factory=list)
    gateways: list[str] = field(default_factory=list)
    dns_servers: list[str] = field(default_factory=list)
    dns_suffixes: list[str] = field(default_factory=list)
    internet_ok: bool = False
    domain: str = ""


def _is_corporate_dns_suffix(suffix: str) -> bool:
    s = (suffix or "").strip().strip(".").lower()
    if not s or "." not in s:
        return False
    if s in GENERIC_DNS_SUFFIXES:
        return False
    # Tên miền mDNS mặc định đơn cấp kiểu `foo.lan` không tính, nhưng `corp.local` / `anhkhuewatch.com.vn` là nội bộ doanh nghiệp
    return True


@dataclass
class EnvProfile:
    os: OsInfo = field(default_factory=OsInfo)
    office: OfficeInfo = field(default_factory=OfficeInfo)
    vpn: VpnInfo = field(default_factory=VpnInfo)
    printers: list[PrinterInfo] = field(default_factory=list)
    cups_running: bool | None = None
    network: NetInfo = field(default_factory=NetInfo)
    collected_at: float = 0.0

    @property
    def on_corporate_lan(self) -> bool:
        """Nhận diện máy Mac đang kết nối trực tiếp vào mạng LAN/Wi-Fi nội bộ công ty (không qua VPN)."""
        if not self.network.connected or self.vpn.connected:
            return False
        has_private_ip = any(
            ip.startswith(("10.", "172.16.", "172.17.", "172.18.", "172.19.", "172.2", "172.30.", "172.31.", "192.168."))
            for ip in self.network.ipv4
        )
        if self.network.domain and has_private_ip:
            return True
        if has_private_ip and any(_is_corporate_dns_suffix(sfx) for sfx in self.network.dns_suffixes):
            return True
        return False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["on_corporate_lan"] = self.on_corporate_lan
        return d

    def to_prompt_summary(self, include_vpn: bool = False) -> str:
        hw = f", RAM {self.os.ram_gb:.0f} GB" if self.os.ram_gb else ""
        lines = [f"- Hệ điều hành: {self.os.friendly_name}{hw}, ngôn ngữ UI: {self.os.ui_language or 'không rõ'}"]
        if self.on_corporate_lan:
            dom_note = f", Domain: {self.network.domain}" if self.network.domain else ""
            lines.append(f"- Vị trí mạng: Mạng LAN/Wi-Fi nội bộ công ty trực tiếp{dom_note} (KHÔNG cần VPN)")
        elif self.network.domain:
            lines.append(f"- Domain máy: {self.network.domain}")
        net_state = "có Internet" if self.network.internet_ok else ("có LAN, mất Internet" if self.network.connected else "mất mạng")
        kinds = ", ".join(self.network.connection_types) or "không rõ"
        lines.append(f"- Mạng: {net_state} ({kinds}; IP: {', '.join(self.network.ipv4[:2]) or 'không có'})")

        # Khử thiên kiến VPN: mặc định KHÔNG thêm dòng "VPN: chưa bật" vào System Prompt
        if self.vpn.connected:
            clients = ", ".join(self.vpn.active_adapters or self.vpn.running_clients or self.vpn.installed_clients) or "VPN"
            lines.append(f"- Kết nối từ xa (VPN): đang bật ({clients})")
        elif include_vpn:
            all_vpns = self.vpn.installed_clients + [f"macOS VPN:{p}" for p in self.vpn.macos_profiles]
            if all_vpns:
                lines.append(f"- VPN cài trên máy: {', '.join(all_vpns)} — trạng thái: chưa bật")
            else:
                lines.append("- VPN cài trên máy: không có")

        if self.office.installed:
            apps = ", ".join(self.office.apps_installed) or "Office for Mac"
            lines.append(
                f"- Office for Mac: {apps} (v{self.office.version or '?'}), "
                f"trạng thái license: {self.office.license_status}, kiểu: {self.office.activation_type}"
            )
        else:
            lines.append("- Office for Mac: chưa phát hiện trong /Applications")

        real_printers = [p for p in self.printers if p.port_kind != "virtual"]
        if real_printers:
            items: list[str] = []
            for p in real_printers[:6]:
                tags = [p.port_kind]
                if p.is_default:
                    tags.append("mặc định")
                if p.work_offline:
                    tags.append("PAUSED/OFFLINE")
                elif p.status and p.status.lower() not in ("idle", "normal", ""):
                    tags.append(f"trạng thái={p.status}")
                if p.queued_jobs:
                    tags.append(f"{p.queued_jobs} lệnh chờ")
                items.append(f"{p.name} ({', '.join(tags)})")
            cups_note = f" | CUPS: {'chạy' if self.cups_running else 'DỪNG'}" if self.cups_running is not None else ""
            lines.append(f"- Máy in: {'; '.join(items)}{cups_note}")
        else:
            lines.append("- Máy in: chưa cài máy in vật lý/mạng nào trong CUPS")
        return "\n".join(lines)


def _run_cmd(args: list[str], timeout_s: float = 4.0) -> str:
    if sys.platform != "darwin":
        return ""
    try:
        cp = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
        return (cp.stdout or "").strip()
    except Exception as e:
        log.debug("Chạy lệnh %s lỗi: %s", args[:2], e)
        return ""


# ---------------- Parsers thuần (kiểm thử độc lập trên mọi OS) ---------------- #


def parse_sw_vers_output(
    raw: str,
    arch: str = "arm64",
    chip: str = "Apple Silicon",
    ram_bytes: int = 0,
    computer_name: str = "",
    lang: str = "",
) -> OsInfo:
    kv: dict[str, str] = {}
    for line in (raw or "").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            kv[k.strip().lower()] = v.strip()
    prod_ver = kv.get("productversion", "")
    build = kv.get("buildversion", "")
    major = 15
    if prod_ver:
        try:
            major = int(prod_ver.split(".")[0])
        except ValueError:
            major = 15
    codename = MACOS_CODENAMES.get(major, "")
    ram_gb = round(ram_bytes / (1024**3), 1) if ram_bytes > 0 else 0.0
    return OsInfo(
        version=f"macos{major}",
        product_version=prod_ver,
        build=build,
        codename=codename,
        arch=arch or "arm64",
        chip=chip or "Apple Silicon",
        ram_gb=ram_gb,
        computer_name=computer_name,
        ui_language=lang,
    )


def parse_scutil_dns(raw: str) -> tuple[list[str], list[str]]:
    """Trả về ``(dns_servers, search_domains)`` từ output của ``scutil --dns``."""
    servers: list[str] = []
    domains: list[str] = []
    for line in (raw or "").splitlines():
        s = line.strip()
        m_ns = re.match(r"nameserver\[\d+\]\s*:\s*(\S+)", s)
        if m_ns:
            ip = m_ns.group(1).strip()
            if ip not in servers:
                servers.append(ip)
            continue
        m_dom = re.match(r"(?:search domain\[\d+\]|domain)\s*:\s*(\S+)", s)
        if m_dom:
            dom = m_dom.group(1).strip().strip(".")
            if dom and dom not in domains:
                domains.append(dom)
    return servers, domains


def parse_ifconfig_output(raw: str) -> tuple[list[str], list[str], list[str]]:
    """Phân tích ``ifconfig`` trên macOS -> ``(lan_ipv4s, active_ifaces, active_utun_ifaces)``."""
    lan_ips: list[str] = []
    active_ifaces: list[str] = []
    utun_ifaces: list[str] = []

    cur_iface = ""
    cur_ips: list[str] = []
    cur_active = False

    def _flush() -> None:
        if not cur_iface:
            return
        # Bỏ qua loopback, bridge ảo Docker/VM và awdl0/llw0 của AirDrop
        if cur_iface.startswith(("lo", "gif", "stf", "awdl", "llw", "anpi", "ap")):
            return
        valid_ips = [ip for ip in cur_ips if not ip.startswith("127.") and not ip.startswith("169.254.")]
        if not valid_ips:
            return
        if cur_iface.startswith(("utun", "ppp", "ipsec", "tun", "tap")):
            utun_ifaces.append(f"{cur_iface} ({valid_ips[0]})")
        elif cur_active or valid_ips:
            active_ifaces.append(cur_iface)
            for ip in valid_ips:
                if ip not in lan_ips:
                    lan_ips.append(ip)

    for line in (raw or "").splitlines():
        m_hdr = re.match(r"^([a-zA-Z0-9]+):\s+flags=", line)
        if m_hdr:
            _flush()
            cur_iface = m_hdr.group(1)
            cur_ips = []
            cur_active = False
            continue
        s = line.strip()
        if s.startswith("inet "):
            parts = s.split()
            if len(parts) >= 2 and IP_RE.fullmatch(parts[1]):
                cur_ips.append(parts[1])
        elif s.startswith("status:"):
            cur_active = "active" in s.lower()
    _flush()
    return lan_ips, active_ifaces, utun_ifaces


def parse_hardware_ports(raw: str) -> dict[str, str]:
    """Ánh xạ ``en0 -> Wi-Fi``, ``en1 -> Thunderbolt Ethernet`` từ ``networksetup -listallhardwareports``."""
    mapping: dict[str, str] = {}
    cur_port = ""
    for line in (raw or "").splitlines():
        s = line.strip()
        if s.lower().startswith("hardware port:"):
            cur_port = s.split(":", 1)[1].strip()
        elif s.lower().startswith("device:") and cur_port:
            dev = s.split(":", 1)[1].strip()
            if dev:
                mapping[dev] = cur_port
            cur_port = ""
    return mapping


def parse_scutil_nc_list(raw: str) -> tuple[list[str], list[str]]:
    """Phân tích ``scutil --nc list`` -> ``(all_vpn_profiles, connected_profiles)``."""
    profiles: list[str] = []
    connected: list[str] = []
    for line in (raw or "").splitlines():
        # Ví dụ: * (Connected)      12345678-... PPP --> L2TP       "Company VPN" [PPP:L2TP]
        m = re.search(r"\((Connected|Disconnected|Connecting)\).*?\"([^\"]+)\"", line, re.IGNORECASE)
        if m:
            state = m.group(1).lower()
            name = m.group(2).strip()
            if name and name not in profiles:
                profiles.append(name)
            if state == "connected" and name not in connected:
                connected.append(name)
    return profiles, connected


def match_vpn_signatures(
    installed_apps: list[str],
    running_procs: list[str],
    utun_adapters: list[str],
    nc_profiles_raw: str = "",
) -> VpnInfo:
    apps_low = [a.lower() for a in installed_apps]
    procs_low = [p.lower() for p in running_procs]

    installed: list[str] = []
    running: list[str] = []

    for sig in VPN_SIGNATURES:
        name = sig["name"]
        if any(any(tok.lower() in app for app in apps_low) for tok in sig["apps"]):
            installed.append(name)
        if any(any(tok.lower() in pr for pr in procs_low) for tok in sig["processes"]):
            running.append(name)
            if name not in installed:
                installed.append(name)

    nc_all, nc_conn = parse_scutil_nc_list(nc_profiles_raw)
    active_adapters = list(nc_conn) + list(utun_adapters)
    # Lưu ý trên macOS: hệ thống luôn có utun0..utun3 IPv6 link-local cho iCloud/BackToMyMac,
    # nhưng parse_ifconfig_output CHỈ thu thập utun có địa chỉ IPv4 thật (inet != 127/169.254), tức tunnel VPN thật đang bật.
    is_connected = bool(nc_conn) or (bool(utun_adapters) and bool(running or nc_all))
    return VpnInfo(
        installed_clients=installed,
        running_clients=running,
        active_adapters=active_adapters,
        macos_profiles=nc_all,
        connected=is_connected,
    )


def classify_printer_uri(name: str, uri: str) -> str:
    if VIRTUAL_PRINTER_PATTERNS.search(name or "") or VIRTUAL_PRINTER_PATTERNS.search(uri or ""):
        return "virtual"
    u = (uri or "").lower()
    if u.startswith(("ipp://", "ipps://", "dnssd://")):
        return "airprint_ipp"
    if u.startswith(("socket://", "lpd://", "http://", "https://")):
        return "network_socket"
    if u.startswith("smb://"):
        return "smb"
    if u.startswith("usb://"):
        return "usb"
    return "other"


def parse_lpstat_output(p_out: str, d_out: str, v_out: str, o_out: str = "") -> list[PrinterInfo]:
    """Phân tích output của ``lpstat -p``, ``lpstat -d``, ``lpstat -v``, ``lpstat -o``."""
    default_name = ""
    m_def = re.search(r"default destination:\s*(\S+)", d_out or "", re.IGNORECASE)
    if m_def:
        default_name = m_def.group(1).strip()

    uris: dict[str, str] = {}
    for line in (v_out or "").splitlines():
        m_v = re.match(r"device for\s+(\S+?):\s*(.+)", line.strip(), re.IGNORECASE)
        if m_v:
            uris[m_v.group(1).strip()] = m_v.group(2).strip()

    jobs_by_printer: dict[str, int] = {}
    for line in (o_out or "").splitlines():
        s = line.strip()
        if not s:
            continue
        # Ví dụ: HP_LaserJet-42  thanhdt  1024  Wed Dec 16 ...
        first_col = s.split()[0]
        if "-" in first_col:
            pname = first_col.rsplit("-", 1)[0]
            jobs_by_printer[pname] = jobs_by_printer.get(pname, 0) + 1

    printers: list[PrinterInfo] = []
    seen: set[str] = set()
    for line in (p_out or "").splitlines():
        s = line.strip()
        m_p = re.match(r"printer\s+(\S+)\s+(.*)", s, re.IGNORECASE)
        if not m_p:
            continue
        name = m_p.group(1).strip()
        rest = m_p.group(2).strip()
        low = rest.lower()
        disabled = "disabled" in low or "paused" in low or "offline" in low
        status = "paused" if disabled else ("printing" if "printing" in low else "idle")
        uri = uris.get(name, "")
        printers.append(
            PrinterInfo(
                name=name,
                is_default=(name == default_name),
                device_uri=uri,
                port_kind=classify_printer_uri(name, uri),
                status=status,
                work_offline=disabled,
                queued_jobs=jobs_by_printer.get(name, 0),
            )
        )
        seen.add(name)

    for name, uri in uris.items():
        if name not in seen:
            printers.append(
                PrinterInfo(
                    name=name,
                    is_default=(name == default_name),
                    device_uri=uri,
                    port_kind=classify_printer_uri(name, uri),
                    status="idle",
                    queued_jobs=jobs_by_printer.get(name, 0),
                )
            )
    return printers


# ---------------- Các hàm dò hệ thống thực tế ---------------- #


def _quick_tcp_ok(host: str, port: int, timeout_s: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True
    except Exception:
        return False


def _detect_os() -> OsInfo:
    lang = ""
    try:
        loc = locale.getlocale()[0] or os.environ.get("LANG", "")
        lang = str(loc).split(".")[0]
    except Exception:
        pass

    if sys.platform != "darwin":
        return OsInfo(
            version="macos15",
            product_version=platform.mac_ver()[0] or "15.0",
            arch=platform.machine() or "arm64",
            computer_name=socket.gethostname(),
            ui_language=lang,
        )

    sw_raw = _run_cmd(["/usr/bin/sw_vers"], timeout_s=2.5)
    chip = _run_cmd(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], timeout_s=1.5) or "Apple Silicon"
    mem_str = _run_cmd(["/usr/sbin/sysctl", "-n", "hw.memsize"], timeout_s=1.5)
    comp_name = _run_cmd(["/usr/sbin/scutil", "--get", "ComputerName"], timeout_s=1.5) or socket.gethostname()
    if not lang:
        lang = _run_cmd(["/usr/bin/defaults", "read", "-g", "AppleLocale"], timeout_s=1.5)
    try:
        ram_bytes = int(mem_str.strip())
    except ValueError:
        ram_bytes = 0
    return parse_sw_vers_output(
        sw_raw,
        arch=platform.machine() or "arm64",
        chip=chip,
        ram_bytes=ram_bytes,
        computer_name=comp_name,
        lang=lang,
    )


def _detect_office() -> OfficeInfo:
    if sys.platform != "darwin":
        return OfficeInfo()
    office_apps = [
        ("Word", Path("/Applications/Microsoft Word.app")),
        ("Excel", Path("/Applications/Microsoft Excel.app")),
        ("PowerPoint", Path("/Applications/Microsoft PowerPoint.app")),
        ("Outlook", Path("/Applications/Microsoft Outlook.app")),
    ]
    found_names: list[str] = []
    version = ""
    for label, bundle in office_apps:
        plist_path = bundle / "Contents" / "Info.plist"
        if plist_path.is_file():
            found_names.append(label)
            if not version:
                try:
                    data = plistlib.loads(plist_path.read_bytes())
                    version = str(data.get("CFBundleShortVersionString") or "")
                except Exception:
                    pass

    if not found_names:
        return OfficeInfo(installed=False)

    vl_plist = Path("/Library/Preferences/com.microsoft.office.licensingV2.plist")
    group_dir = Path.home() / "Library" / "Group Containers" / "UBF8T346G9.Office"
    if vl_plist.is_file():
        return OfficeInfo(
            installed=True,
            version=version,
            apps_installed=found_names,
            install_type="app_bundle",
            license_status="licensed",
            activation_type="volume_serializer",
            raw_summary="Đã cài đặt Volume License Serializer (licensingV2.plist)",
        )
    if group_dir.is_dir():
        has_sub = any(group_dir.glob("*License*")) or (group_dir / "Licenses").is_dir()
        return OfficeInfo(
            installed=True,
            version=version,
            apps_installed=found_names,
            install_type="app_bundle",
            license_status="m365_signed_in" if has_sub else "unknown",
            activation_type="m365",
            raw_summary="Dùng hồ sơ người dùng Microsoft 365 trong Group Containers",
        )
    return OfficeInfo(
        installed=True,
        version=version,
        apps_installed=found_names,
        install_type="app_bundle",
    )


def _detect_network_and_vpn() -> tuple[NetInfo, VpnInfo]:
    if sys.platform != "darwin":
        return NetInfo(), VpnInfo()

    ifconfig_raw = _run_cmd(["/sbin/ifconfig"], timeout_s=2.5)
    ports_raw = _run_cmd(["/usr/sbin/networksetup", "-listallhardwareports"], timeout_s=2.5)
    dns_raw = _run_cmd(["/usr/sbin/scutil", "--dns"], timeout_s=2.5)
    route_raw = _run_cmd(["/sbin/route", "-n", "get", "default"], timeout_s=2.0)
    nc_raw = _run_cmd(["/usr/sbin/scutil", "--nc", "list"], timeout_s=2.0)

    lan_ips, active_devs, utun_devs = parse_ifconfig_output(ifconfig_raw)
    port_map = parse_hardware_ports(ports_raw)
    conn_types: list[str] = []
    for dev in active_devs:
        label = port_map.get(dev, dev)
        kind = "Wi-Fi" if "wi-fi" in label.lower() or "airport" in label.lower() else (
            "Ethernet" if "ethernet" in label.lower() or "lan" in label.lower() else label
        )
        if kind not in conn_types:
            conn_types.append(kind)

    gateways: list[str] = []
    for line in route_raw.splitlines():
        s = line.strip()
        if s.lower().startswith("gateway:"):
            gw = s.split(":", 1)[1].strip()
            if gw:
                gateways.append(gw)

    dns_servers, dns_suffixes = parse_scutil_dns(dns_raw)
    ad_raw = _run_cmd(["/usr/sbin/dsconfigad", "-show"], timeout_s=2.0)
    domain = ""
    for line in ad_raw.splitlines():
        if "active directory domain" in line.lower() and "=" in line:
            domain = line.split("=", 1)[1].strip()
            break
    if not domain:
        corp_sfx = [s for s in dns_suffixes if _is_corporate_dns_suffix(s)]
        if corp_sfx:
            domain = corp_sfx[0]

    installed_apps: list[str] = []
    for app_folder in (Path("/Applications"), Path.home() / "Applications"):
        if app_folder.is_dir():
            try:
                installed_apps.extend(p.name for p in app_folder.iterdir() if p.suffix.lower() == ".app")
            except Exception:
                pass
    ps_raw = _run_cmd(["/bin/ps", "-axo", "comm"], timeout_s=2.5)
    running_procs = [Path(line.strip()).name for line in ps_raw.splitlines() if line.strip()]

    vpn_info = match_vpn_signatures(installed_apps, running_procs, utun_devs, nc_raw)
    connected = bool(lan_ips or vpn_info.connected)
    internet_ok = _quick_tcp_ok("1.1.1.1", 443, 1.3) if connected else False

    net_info = NetInfo(
        connected=connected,
        connection_types=conn_types,
        ipv4=lan_ips,
        gateways=gateways,
        dns_servers=dns_servers,
        dns_suffixes=dns_suffixes,
        internet_ok=internet_ok,
        domain=domain,
    )
    return net_info, vpn_info


def _detect_printers() -> tuple[list[PrinterInfo], bool | None]:
    if sys.platform != "darwin":
        return [], None
    r_out = _run_cmd(["/usr/bin/lpstat", "-r"], timeout_s=2.0)
    cups_running = ("is running" in r_out.lower()) if r_out else None
    p_out = _run_cmd(["/usr/bin/lpstat", "-p"], timeout_s=2.5)
    d_out = _run_cmd(["/usr/bin/lpstat", "-d"], timeout_s=2.0)
    v_out = _run_cmd(["/usr/bin/lpstat", "-v"], timeout_s=2.5)
    o_out = _run_cmd(["/usr/bin/lpstat", "-o"], timeout_s=2.5)
    return parse_lpstat_output(p_out, d_out, v_out, o_out), cups_running


_CACHE_LOCK = threading.Lock()
_CACHED_ENV: EnvProfile | None = None
_CACHE_TTL_S = 600.0


def get_cached_env() -> EnvProfile | None:
    with _CACHE_LOCK:
        return _CACHED_ENV


def discover(refresh: bool = False) -> EnvProfile:
    global _CACHED_ENV
    now = time.time()
    with _CACHE_LOCK:
        if not refresh and _CACHED_ENV is not None and (now - _CACHED_ENV.collected_at) < _CACHE_TTL_S:
            return _CACHED_ENV

    os_info = _detect_os()
    office_info = _detect_office()
    net_info, vpn_info = _detect_network_and_vpn()
    printers, cups_ok = _detect_printers()

    prof = EnvProfile(
        os=os_info,
        office=office_info,
        vpn=vpn_info,
        printers=printers,
        cups_running=cups_ok,
        network=net_info,
        collected_at=now,
    )
    with _CACHE_LOCK:
        _CACHED_ENV = prof
    return prof


def quick_machine_summary(env: EnvProfile | None = None) -> dict[str, str]:
    """Đọc thông tin tóm tắt máy Mac tức thì (< 2ms, không gọi tiến trình chậm) cho hộp thoại Giới thiệu."""
    cached = env or get_cached_env()
    hostname = (cached.os.computer_name if cached and cached.os.computer_name else "") or socket.gethostname()
    user = os.environ.get("USER") or os.environ.get("USERNAME") or "user"
    os_str = cached.os.friendly_name if cached else f"macOS {platform.mac_ver()[0] or ''} ({platform.machine()})"
    chip = cached.os.chip if cached and cached.os.chip else (platform.processor() or "Apple Silicon")
    ram = f"{cached.os.ram_gb:.0f} GB" if (cached and cached.os.ram_gb) else "—"
    ips = ", ".join(cached.network.ipv4[:2]) if (cached and cached.network.ipv4) else ""
    if not ips:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(0.15)
                s.connect(("10.255.255.255", 1))
                ips = s.getsockname()[0]
        except Exception:
            ips = "—"
    domain = (cached.network.domain if cached and cached.network.domain else "") or "—"
    return {
        "hostname": hostname,
        "user": user,
        "os": os_str,
        "cpu": chip,
        "ram": ram,
        "ip": ips or "—",
        "domain": domain,
    }
