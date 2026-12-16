"""Danh mục tool chẩn đoán chỉ đọc trên macOS (không sudo) cho Qwen3.5-9B."""
from __future__ import annotations

from dataclasses import asdict
import json
import logging
import re
import sys
from typing import Any, Callable

from ..brain.intent import ItTopic
from ..env.discovery import discover, parse_lpstat_output
from .runner import dns_resolve, run_cmd_readonly, tcp_check, tcp_check_many, validate_port
from .settings_catalog import ALLOWED_SETTINGS_TARGETS, CATALOG, open_settings_target
from .system_diagnostics import (
    read_proxy_and_hosts,
    tool_app_event_logs,
    tool_service_status,
    tool_system_health_check,
)

log = logging.getLogger(__name__)

HOST_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")

OPEN_SETTINGS_TOOL = "open_settings_page"
OPEN_NOT_REQUESTED_MSG = (
    "Người dùng KHÔNG yêu cầu mở trang cài đặt trong lượt này nên app đã chặn việc tự mở. "
    "Hãy đặt mã trang vào trường `open` của bước tương ứng trong `steps` để người dùng tự bấm nút Mở cài đặt."
)


def validate_hostname(host: str | None) -> str | None:
    if not host:
        return None
    h = host.strip()
    if not HOST_RE.match(h) or ".." in h:
        raise ValueError(f"Tên máy chủ không hợp lệ: {host!r}")
    return h


def parse_target_endpoint(raw_host: str | None) -> tuple[str | None, int | None, str]:
    """Tách an toàn tên máy chủ, cổng từ ``smb://srv/share``, ``\\\\srv\\share``, ``AKSG-SQL0\\SQLEXPRESS`` hoặc ``https://erp:8443``."""
    if not raw_host:
        return None, None, ""
    s = raw_host.strip().strip('"').strip("'")
    note_parts: list[str] = []
    extracted_port: int | None = None

    # Bóc URL smb://, afp://, http://, https://
    m_scheme = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*)://([^/?#]+)(/[^?#]*)?", s)
    if m_scheme:
        scheme = m_scheme.group(1).lower()
        authority = m_scheme.group(2)
        path_part = (m_scheme.group(3) or "").strip("/")
        if "@" in authority:
            authority = authority.rsplit("@", 1)[1]
        if scheme == "https":
            extracted_port = 443
        elif scheme == "http":
            extracted_port = 80
        elif scheme in ("smb", "cifs"):
            extracted_port = 445
            if path_part:
                note_parts.append(f"share={path_part.split('/')[0]}")
        elif scheme == "afp":
            extracted_port = 548
        s = authority

    if s.startswith("\\\\"):
        parts = [p for p in s.lstrip("\\").split("\\") if p]
        if parts:
            s = parts[0]
            if len(parts) > 1:
                note_parts.append(f"share={parts[1]}")
            if extracted_port is None:
                extracted_port = 445
    elif "\\" in s:
        host_part, inst_part = s.split("\\", 1)
        s = host_part.strip()
        if inst_part.strip():
            note_parts.append(f"instance={inst_part.strip()}")
            if extracted_port is None:
                extracted_port = 1433

    m_hp = re.match(r"^([A-Za-z0-9._-]+)[:|,]([0-9]{1,5})$", s)
    if m_hp:
        s = m_hp.group(1)
        vp = validate_port(m_hp.group(2))
        if vp is not None:
            extracted_port = vp

    clean_host = validate_hostname(s)
    return clean_host, extracted_port, ", ".join(note_parts)


def open_whitelisted_target(target: str) -> str:
    return open_settings_target(target)


def _tool_get_env_profile(args: dict[str, Any], _company: dict) -> str:
    prof = discover(refresh=bool(args.get("refresh", False)))
    return json.dumps(prof.to_dict(), ensure_ascii=False)


def _interpret_host_probe(
    host: str,
    dns_ips: list[str],
    ping_ok: bool,
    tcp_ports: dict[str, dict[str, Any]],
    explicit_ports: list[int],
    on_corp_lan: bool,
) -> str:
    if not dns_ips:
        if on_corp_lan:
            return (
                f"Máy Mac đang ở trực tiếp mạng nội bộ công ty nhưng không phân giải được DNS cho '{host}' "
                "-> Kiểm tra gõ sai tên máy chủ, bản ghi DNS nội bộ không tồn tại, hoặc DNS trong System Settings > Network."
            )
        return (
            f"Không phân giải được DNS cho '{host}' "
            "-> Kiểm tra lại chính tả tên máy chủ, DNS hiện tại, hoặc máy đang ở ngoài mạng nội bộ chứa máy chủ này."
        )

    any_port_open = any(bool(v.get("open")) for v in tcp_ports.values())
    if explicit_ports:
        req_keys = [str(p) for p in explicit_ports if str(p) in tcp_ports]
        all_req_open = bool(req_keys) and all(bool(tcp_ports[k].get("open")) for k in req_keys)
        if all_req_open:
            return (
                f"Mạng, DNS ({', '.join(dns_ips[:2])}) và cổng TCP {', '.join(req_keys)} tới '{host}' ĐỀU THÔNG SUỐT "
                "-> LOẠI TRỪ hoàn toàn lỗi mạng/VPN. Nguyên nhân nằm ở tầng ứng dụng (sai tài khoản/mật khẩu, "
                "thiếu phân quyền thư mục/database, chứng chỉ TLS hoặc lỗi cấu hình phần mềm)."
            )
        if ping_ok or any_port_open:
            closed_keys = [k for k in req_keys if not tcp_ports[k].get("open")]
            return (
                f"Mạng và DNS tới '{host}' ({', '.join(dns_ips[:2])}) THÔNG SUỐT (máy chủ đang phản hồi trên mạng), "
                f"nhưng cổng dịch vụ {', '.join(closed_keys)} đóng/từ chối kết nối -> KHÔNG PHẢI lỗi mất mạng hay VPN; "
                "nguyên nhân do dịch vụ trên máy chủ đang dừng, tường lửa chặn cổng đó, hoặc sai cổng dịch vụ."
            )

    if any_port_open:
        open_list = [k for k, v in tcp_ports.items() if v.get("open")]
        return (
            f"Đã phân giải DNS ({', '.join(dns_ips[:2])}) và kết nối TCP thông suốt tới '{host}' tại cổng {', '.join(open_list)} "
            "-> Đường truyền mạng tới máy chủ hoạt động bình thường (loại trừ lỗi mất mạng/VPN)."
        )
    if ping_ok:
        return (
            f"Máy chủ '{host}' ({', '.join(dns_ips[:2])}) phản hồi Ping bình thường nhưng các cổng TCP thử nghiệm đều đóng "
            "-> Đường truyền mạng thông suốt (KHÔNG phải lỗi VPN/Wi-Fi); kiểm tra đúng cổng dịch vụ hoặc dịch vụ trên máy chủ."
        )
    return (
        f"Đã phân giải tên '{host}' thành {', '.join(dns_ips[:2])} nhưng máy chủ không phản hồi Ping và các cổng TCP "
        "-> Máy chủ đích đang tắt, chặn tường lửa khác VLAN, hoặc không có tuyến đường tới dải IP này."
    )


def _ping_once_macos(host: str) -> bool:
    if sys.platform != "darwin":
        return False
    clean = validate_hostname(host)
    if not clean:
        return False
    out = run_cmd_readonly(["/sbin/ping", "-c", "1", "-W", "1500", clean], timeout_s=3.0)
    return "1 packets received" in out or "1 received" in out or "bytes from" in out


def _tool_network_check(args: dict[str, Any], company: dict) -> str:
    prof = discover(refresh=False)
    extra_host, inferred_port, endpoint_note = (
        parse_target_endpoint(str(args.get("host"))) if args.get("host") else (None, None, "")
    )
    corp_host = validate_hostname((company.get("vpn") or {}).get("test_host")) if (company.get("vpn") or {}).get("test_host") else None

    explicit_ports: list[int] = []
    single_port = validate_port(args.get("port"))
    if single_port is not None:
        explicit_ports.append(single_port)
    for p in args.get("ports") or []:
        vp = validate_port(p)
        if vp is not None and vp not in explicit_ports:
            explicit_ports.append(vp)
    if not explicit_ports and inferred_port is not None:
        explicit_ports.append(inferred_port)
    explicit_ports = explicit_ports[:6]

    proxy_info = read_proxy_and_hosts().get("proxy", {})
    corp_lan = prof.on_corporate_lan

    report: dict[str, Any] = {
        "on_corporate_lan": corp_lan,
        "ipv4": prof.network.ipv4,
        "connection_types": prof.network.connection_types,
        "gateways": prof.network.gateways,
        "dns_servers": prof.network.dns_servers,
        "dns_suffixes": prof.network.dns_suffixes,
        "system_proxy": {
            "enabled": bool(proxy_info.get("proxy_enabled")),
            "server": proxy_info.get("proxy_server") or "",
            "auto_config_url": proxy_info.get("auto_config_url") or "",
        },
        "checks": {},
    }
    if prof.network.gateways:
        gw = prof.network.gateways[0]
        try:
            gw_ok = _ping_once_macos(gw) if validate_hostname(gw) else False
        except ValueError:
            gw_ok = False
        report["checks"]["gateway_ping"] = {"host": gw, "reachable": gw_ok}

    ok_cf, ms_cf = tcp_check("1.1.1.1", 443, 1.8)
    report["checks"]["internet_tcp_1_1_1_1_443"] = {"ok": ok_cf, "latency_ms": ms_cf}
    dns_ips = dns_resolve("www.apple.com")
    report["checks"]["dns_apple_com"] = {"ok": bool(dns_ips), "ips": dns_ips}

    if corp_host:
        c_ips = dns_resolve(corp_host)
        c_ok443, c_ms443 = tcp_check(corp_host, 443, 1.8) if c_ips else (False, 0.0)
        if c_ips and not prof.vpn.connected:
            corp_lan = True
            report["on_corporate_lan"] = True
        report["checks"]["company_intranet"] = {
            "host": corp_host,
            "dns_ips": c_ips,
            "tcp_443": c_ok443,
            "latency_ms": c_ms443,
        }

    if extra_host:
        ips = dns_resolve(extra_host)
        probe_ports = explicit_ports if explicit_ports else [80, 443, 445, 1433]
        ping_ok = False
        tcp_map: dict[str, dict[str, Any]] = {}
        if ips:
            ping_ok = _ping_once_macos(extra_host)
            tcp_map = tcp_check_many(extra_host, probe_ports, timeout_s=1.5)
            if not prof.vpn.connected and any(ip.startswith(("10.", "172.", "192.168.")) for ip in ips) and (
                ping_ok or any(v.get("open") for v in tcp_map.values())
            ):
                corp_lan = True
                report["on_corporate_lan"] = True

        host_entry: dict[str, Any] = {
            "host": extra_host,
            "dns_ips": ips,
            "ping_reachable": ping_ok,
            "tcp_ports": tcp_map,
            "tcp_443": bool((tcp_map.get("443") or {}).get("open")) if "443" in tcp_map else (tcp_check(extra_host, 443, 1.5)[0] if ips else False),
            "interpretation": _interpret_host_probe(extra_host, ips, ping_ok, tcp_map, explicit_ports, corp_lan),
        }
        if endpoint_note:
            host_entry["parsed_endpoint_note"] = endpoint_note
        report["checks"]["requested_host"] = host_entry

    return json.dumps(report, ensure_ascii=False)


def _tool_vpn_status(_args: dict[str, Any], company: dict) -> str:
    prof = discover(refresh=True)
    res: dict[str, Any] = {
        "installed_clients": prof.vpn.installed_clients,
        "running_clients": prof.vpn.running_clients,
        "active_adapters": prof.vpn.active_adapters,
        "macos_profiles": prof.vpn.macos_profiles,
        "connected": prof.vpn.connected,
        "internet_ok": prof.network.internet_ok,
    }
    test_host = (company.get("vpn") or {}).get("test_host")
    if test_host:
        try:
            h = validate_hostname(str(test_host))
            if h:
                ips = dns_resolve(h)
                ok, ms = tcp_check(h, 443, 2.0) if ips else (False, 0.0)
                res["intranet_probe"] = {"host": h, "resolved": ips, "tcp_443": ok, "latency_ms": ms}
        except ValueError:
            pass
    return json.dumps(res, ensure_ascii=False)


def _tool_printer_status(_args: dict[str, Any], _company: dict) -> str:
    if sys.platform != "darwin":
        return json.dumps({"cups_scheduler": "unknown", "default_printer": "", "printers": [], "raw_jobs": []}, ensure_ascii=False)
    r_out = run_cmd_readonly(["/usr/bin/lpstat", "-r"], timeout_s=2.0)
    p_out = run_cmd_readonly(["/usr/bin/lpstat", "-p"], timeout_s=2.5)
    d_out = run_cmd_readonly(["/usr/bin/lpstat", "-d"], timeout_s=2.0)
    v_out = run_cmd_readonly(["/usr/bin/lpstat", "-v"], timeout_s=2.5)
    o_out = run_cmd_readonly(["/usr/bin/lpstat", "-o"], timeout_s=2.5)
    printers = parse_lpstat_output(p_out, d_out, v_out, o_out)
    default_name = next((p.name for p in printers if p.is_default), "")
    return json.dumps(
        {
            "cups_scheduler": "running" if "is running" in r_out.lower() else (r_out or "unknown"),
            "default_printer": default_name,
            "printers": [asdict(p) for p in printers],
            "raw_jobs": [ln.strip() for ln in o_out.splitlines() if ln.strip()][:20],
        },
        ensure_ascii=False,
    )


def _tool_office_license_status(_args: dict[str, Any], _company: dict) -> str:
    prof = discover(refresh=True)
    return json.dumps(
        {
            "office": asdict(prof.office),
            "domain": prof.network.domain,
            "on_corporate_lan": prof.on_corporate_lan,
        },
        ensure_ascii=False,
    )


def _tool_open_settings_page(args: dict[str, Any], _company: dict) -> str:
    return open_whitelisted_target(str(args.get("target") or ""))


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "system_health_check",
            "description": (
                "Kiểm tra sâu sức khỏe máy Mac cục bộ: dung lượng trống Macintosh HD & các ổ /Volumes/*, RAM & memory pressure, "
                "thời gian uptime, tiến trình ngốn RAM/treo, ổ mạng SMB đang mount, Proxy hệ thống (scutil --proxy) & /etc/hosts, "
                "và kiểm tra quyền POSIX / cờ Gatekeeper quarantine / tiến trình giữ khóa tệp hoặc file khóa ~$ Office."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "process_name": {
                        "type": "string",
                        "description": "Tên ứng dụng/tiến trình trên Mac cần soi chi tiết, vd 'Microsoft Excel', 'Safari', 'Finder', 'Outlook' (tùy chọn)",
                    },
                    "check_path": {
                        "type": "string",
                        "description": "Đường dẫn tệp hoặc thư mục trên Mac (vd '~/Downloads/App.app' hoặc '/Volumes/ketoan/BaoCao.xlsx') để kiểm tra quyền, khóa tệp và quarantine (tùy chọn)",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "app_event_logs",
            "description": (
                "Đọc báo cáo lỗi crash/hang (.ips/.crash/.spin) trong DiagnosticReports và lỗi Unified Log gần đây trên macOS "
                "để tìm nguyên nhân gốc thực sự của sự cố ứng dụng hoặc hệ thống."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Tên ứng dụng hoặc từ khóa cần lọc, vd 'Excel', 'Outlook', 'Safari', 'SMB', 'CUPS' (để trống nếu muốn xem mọi lỗi gần nhất)",
                    },
                    "minutes": {
                        "type": "integer",
                        "description": "Khoảng thời gian lùi về trước tính bằng phút (mặc định 180)",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "service_status",
            "description": (
                "Kiểm tra trạng thái các dịch vụ nền macOS (launchctl list, CUPS org.cups.cupsd, dịch vụ cập nhật Microsoft, VPN daemon...) "
                "hoặc tìm dịch vụ launchd theo từ khóa."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "search": {
                        "type": "string",
                        "description": "Từ khóa tên dịch vụ launchd cần kiểm tra, vd 'cups', 'microsoft', 'forti', 'smb' (tùy chọn)",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "network_check",
            "description": (
                "Kiểm tra đường truyền mạng macOS, Proxy hệ thống, phân giải DNS, Ping và kết nối cổng TCP dịch vụ cụ thể tới máy chủ "
                "(vd SMB File Share port=445, SQL Server port=1433, Web port=80/443/8080). "
                "CHỈ gọi khi thông báo lỗi hoặc câu hỏi thực sự liên quan tới kết nối máy chủ / mạng / web / thư mục SMB."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "host": {
                        "type": "string",
                        "description": "Tên máy chủ, tên miền hoặc IP cần kiểm tra (hỗ trợ cả dạng smb://server/share hoặc SERVER\\INSTANCE)",
                    },
                    "port": {
                        "type": "integer",
                        "description": "Cổng TCP của dịch vụ cần kiểm tra (vd 445 cho SMB/Share, 1433 cho SQL, 443/80/8080 cho Web)",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "printer_status",
            "description": "Liệt kê máy in CUPS (lpstat), máy in mặc định, trạng thái Paused/Disabled và các lệnh in đang kẹt trong hàng đợi.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "office_license_status",
            "description": "Kiểm tra phiên bản Microsoft Office for Mac (Word/Excel/PowerPoint/Outlook) và kiểu kích hoạt (Microsoft 365 / Volume License Serializer).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_env_profile",
            "description": "Đọc thông tin tổng quan môi trường máy Mac (phiên bản macOS, chip Apple Silicon, RAM, Office, máy in, mạng nội bộ). Chỉ đọc, không cần Admin.",
            "parameters": {
                "type": "object",
                "properties": {"refresh": {"type": "boolean", "description": "Đặt true nếu cần quét lại mới nhất"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "vpn_status",
            "description": (
                "CHỈ gọi khi người dùng hỏi đích danh về VPN, HOẶC sau khi network_check xác nhận máy Mac đang ở NGOÀI mạng LAN công ty "
                "(on_corporate_lan=false) và không kết nối được máy chủ nội bộ. TUYỆT ĐỐI KHÔNG gọi cho lỗi ứng dụng cục bộ, Excel/Word, tệp, in ấn hay khi máy đang ở trong LAN công ty."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

OPEN_SETTINGS_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": OPEN_SETTINGS_TOOL,
        "description": (
            "Mở đúng 1 trang macOS System Settings / Tiện ích hệ thống mà người dùng VỪA YÊU CẦU MỞ RÕ RÀNG "
            "(chỉ mở giao diện, không thay đổi cài đặt). Cấm dùng khi người dùng chỉ hỏi lỗi hoặc hỏi cách làm."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "enum": [t.key for t in CATALOG],
                    "description": "Mã trang System Settings khớp nhất với yêu cầu",
                }
            },
            "required": ["target"],
        },
    },
}


def tools_for_turn(allow_open_settings: bool = False) -> list[dict[str, Any]]:
    tools = list(TOOL_SCHEMAS)
    if allow_open_settings:
        tools.append(OPEN_SETTINGS_TOOL_SCHEMA)
    return tools


_HANDLERS: dict[str, Callable[[dict[str, Any], dict], str]] = {
    "system_health_check": tool_system_health_check,
    "app_event_logs": tool_app_event_logs,
    "service_status": tool_service_status,
    "get_env_profile": _tool_get_env_profile,
    "network_check": _tool_network_check,
    "vpn_status": _tool_vpn_status,
    "printer_status": _tool_printer_status,
    "office_license_status": _tool_office_license_status,
    "open_settings_page": _tool_open_settings_page,
}


def execute_tool(
    name: str,
    arguments: dict[str, Any] | str | None,
    company_profile: dict | None = None,
    allow_open_settings: bool = False,
) -> str:
    handler = _HANDLERS.get(name)
    if not handler:
        return json.dumps({"error": f"Tool không tồn tại: {name}"}, ensure_ascii=False)
    if name == OPEN_SETTINGS_TOOL and not allow_open_settings:
        return json.dumps({"error": OPEN_NOT_REQUESTED_MSG}, ensure_ascii=False)
    if isinstance(arguments, str):
        try:
            args = json.loads(arguments) if arguments.strip() else {}
        except Exception:
            args = {}
    elif isinstance(arguments, dict):
        args = arguments
    else:
        args = {}
    try:
        return handler(args, company_profile or {})
    except Exception as e:
        log.warning("Tool %s báo lỗi: %s", name, e)
        return json.dumps({"error": str(e)}, ensure_ascii=False)


def prefetch_diagnostics(topic: ItTopic | None, company_profile: dict | None = None) -> str:
    mapping = {
        ItTopic.PRINTER: "printer_status",
        ItTopic.VPN: "vpn_status",
        ItTopic.OFFICE: "office_license_status",
        ItTopic.NETWORK: "network_check",
    }
    tname = mapping.get(topic) if topic else None
    if not tname:
        return ""
    return f"[{tname}]\n{execute_tool(tname, {}, company_profile)}"
