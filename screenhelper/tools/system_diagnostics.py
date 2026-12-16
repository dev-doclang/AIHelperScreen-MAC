"""Các công cụ chẩn đoán sâu hệ thống macOS (100% CHỈ ĐỌC, quyền user thường, không sudo).

Cung cấp dữ liệu thực chứng ở các tầng hệ thống trên MacBook Apple Silicon:
1. Nhật ký lỗi ứng dụng & hệ thống: tệp crash/hang ``.ips`` trong ``~/Library/Logs/DiagnosticReports``
   và ``/Library/Logs/DiagnosticReports``, kết hợp Unified Log (``/usr/bin/log show``).
2. Sức khỏe tài nguyên máy: RAM vật lý, ``vm_stat`` memory pressure, thời gian uptime (``kern.boottime``),
   dung lượng trống ổ ``Macintosh HD`` (``/``) và các ổ gắn ngoài / SMB (``/Volumes/*``).
3. Tiến trình đang ngốn tài nguyên hoặc trạng thái treo, kiểm tra khóa tệp (``lsof`` + file khóa ``~$`` của Word/Excel),
   thuộc tính ``com.apple.quarantine`` (Gatekeeper) và quyền truy cập POSIX ``errno``.
4. Cấu hình Proxy hệ thống (``scutil --proxy``), file ``/etc/hosts``, ổ mạng SMB đang mount và dịch vụ ``launchctl``.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import errno
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import time
from typing import Any

from .runner import run_cmd_readonly

ERRNO_HINTS: dict[int, str] = {
    errno.ENOENT: "Không tìm thấy tệp hoặc thư mục tại đường dẫn này (No such file or directory).",
    errno.EACCES: "Bị từ chối quyền truy cập (Permission denied) — lỗi phân quyền POSIX/ACL hoặc chưa cấp quyền Files & Folders trong System Settings > Privacy & Security, KHÔNG phải lỗi mất mạng.",
    errno.EPERM: "Thao tác không được phép (Operation not permitted) — thường do macOS TCC Privacy (Full Disk Access / Files & Folders) hoặc tệp bị khóa cờ uchg.",
    errno.EBUSY: "Tệp hoặc ổ đĩa đang bận/được giữ bởi một tiến trình khác (Resource busy).",
    errno.EROFS: "Ổ đĩa hoặc image đang ở chế độ chỉ đọc (Read-only file system — ví dụ đang chạy trực tiếp từ file .dmg chưa chép ra Applications).",
    errno.ENOSPC: "Ổ đĩa đã hết dung lượng trống (No space left on device).",
    errno.ETIMEDOUT: "Hết thời gian chờ kết nối tới ổ mạng (Operation timed out).",
    errno.ECONNREFUSED: "Máy chủ từ chối kết nối (Connection refused).",
}

SAFE_FILTER_RE = re.compile(r"[^0-9A-Za-zÀ-ỹ._\-\s/]")


def _sanitize_filter(raw: Any, max_len: int = 80) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    s = SAFE_FILTER_RE.sub("", s).strip()
    return s[:max_len]


def parse_vm_stat(raw: str, total_bytes: int = 0) -> dict[str, Any]:
    """Phân tích output của ``vm_stat`` trên macOS (Apple Silicon thường dùng page size 16384 bytes)."""
    page_size = 16384
    m_ps = re.search(r"page size of\s+(\d+)\s+bytes", raw or "", re.IGNORECASE)
    if m_ps:
        page_size = int(m_ps.group(1))

    pages: dict[str, int] = {}
    for line in (raw or "").splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        num_s = v.strip().rstrip(".")
        if num_s.isdigit():
            pages[k.strip().lower()] = int(num_s)

    free_p = pages.get("pages free", 0) + pages.get("pages speculative", 0)
    purge_p = pages.get("pages purgeable", 0)
    inact_p = pages.get("pages inactive", 0)
    wired_p = pages.get("pages wired down", 0)
    comp_p = pages.get("pages occupied by compressor", 0)
    act_p = pages.get("pages active", 0)

    gb = 1024**3
    avail_bytes = (free_p + inact_p + purge_p) * page_size
    used_bytes = (act_p + wired_p + comp_p) * page_size
    if total_bytes <= 0:
        total_bytes = avail_bytes + used_bytes

    out: dict[str, Any] = {}
    if total_bytes > 0:
        total_gb = round(total_bytes / gb, 2)
        avail_gb = round(avail_bytes / gb, 2)
        used_pct = min(100, max(0, int(round(((total_bytes - avail_bytes) / total_bytes) * 100))))
        out["ram_total_gb"] = total_gb
        out["ram_available_gb"] = avail_gb
        out["ram_used_percent"] = used_pct
        out["compressed_gb"] = round((comp_p * page_size) / gb, 2)
        out["high_memory_pressure"] = bool(used_pct >= 90 or avail_gb < 0.8)
    return out


def read_memory_and_uptime() -> dict[str, Any]:
    out: dict[str, Any] = {}
    if sys.platform == "darwin":
        mem_s = run_cmd_readonly(["/usr/sbin/sysctl", "-n", "hw.memsize"], timeout_s=1.5)
        vm_s = run_cmd_readonly(["/usr/bin/vm_stat"], timeout_s=1.5)
        boot_s = run_cmd_readonly(["/usr/sbin/sysctl", "-n", "kern.boottime"], timeout_s=1.5)
        try:
            total_b = int(mem_s.strip())
        except ValueError:
            total_b = 0
        out.update(parse_vm_stat(vm_s, total_bytes=total_b))
        m_sec = re.search(r"sec\s*=\s*(\d+)", boot_s)
        if m_sec:
            up_h = round(max(0.0, time.time() - int(m_sec.group(1))) / 3600.0, 1)
            out["uptime_hours"] = up_h
            out["uptime_days"] = round(up_h / 24.0, 1)
    else:
        # Chế độ kiểm thử trên máy dev không phải macOS
        usage = shutil.disk_usage(Path.home())
        out["ram_total_gb"] = 16.0
        out["ram_available_gb"] = 8.0
        out["ram_used_percent"] = 50
        out["high_memory_pressure"] = False
        _ = usage
    return out


def read_disk_space() -> list[dict[str, Any]]:
    """Đọc dung lượng ổ hệ thống ``/`` và các ổ đang gắn trong ``/Volumes``."""
    gb = 1024**3
    targets: list[tuple[str, Path, str]] = []
    if sys.platform == "darwin":
        targets.append(("Macintosh HD (/)", Path("/"), "system"))
        vol_root = Path("/Volumes")
        if vol_root.is_dir():
            try:
                for p in sorted(vol_root.iterdir()):
                    if p.is_symlink() or not p.is_dir():
                        continue
                    targets.append((p.name, p, "volume"))
            except Exception:
                pass
    else:
        home_anchor = Path(Path.home().anchor or "/")
        targets.append((str(home_anchor), home_anchor, "system"))

    out: list[dict[str, Any]] = []
    for label, path_obj, kind in targets[:12]:
        item: dict[str, Any] = {"volume": label, "mount_point": str(path_obj), "type": kind}
        try:
            usage = shutil.disk_usage(path_obj)
            total_gb = round(usage.total / gb, 2)
            free_gb = round(usage.free / gb, 2)
            free_pct = round((usage.free / usage.total) * 100.0, 1) if usage.total > 0 else 0.0
            item.update(
                {
                    "accessible": True,
                    "total_gb": total_gb,
                    "free_gb": free_gb,
                    "free_percent": free_pct,
                    "low_space_warning": bool(kind == "system" and (free_gb < 5.0 or free_pct < 5.0)),
                }
            )
        except OSError as exc:
            item.update(
                {
                    "accessible": False,
                    "errno": exc.errno,
                    "error": ERRNO_HINTS.get(exc.errno or 0, str(exc)),
                }
            )
        out.append(item)
    return out


def parse_scutil_proxy(raw: str) -> dict[str, Any]:
    kv: dict[str, str] = {}
    for line in (raw or "").splitlines():
        if ":" in line and not line.strip().startswith(("<", "}")):
            k, v = line.split(":", 1)
            kv[k.strip()] = v.strip()
    http_on = kv.get("HTTPEnable") == "1"
    https_on = kv.get("HTTPSEnable") == "1"
    pac_on = kv.get("ProxyAutoConfigEnable") == "1"
    server = ""
    if http_on and kv.get("HTTPProxy"):
        server = f"{kv['HTTPProxy']}:{kv.get('HTTPPort', '')}".rstrip(":")
    elif https_on and kv.get("HTTPSProxy"):
        server = f"{kv['HTTPSProxy']}:{kv.get('HTTPSPort', '')}".rstrip(":")
    return {
        "proxy_enabled": bool(http_on or https_on or pac_on),
        "proxy_server": server,
        "auto_config_url": kv.get("ProxyAutoConfigURLString", "") if pac_on else "",
    }


def read_proxy_and_hosts() -> dict[str, Any]:
    raw_proxy = run_cmd_readonly(["/usr/sbin/scutil", "--proxy"], timeout_s=2.0) if sys.platform == "darwin" else ""
    proxy = parse_scutil_proxy(raw_proxy)
    env_p: dict[str, str] = {}
    for env_key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        val = os.environ.get(env_key) or os.environ.get(env_key.lower())
        if val:
            env_p[env_key] = val
    proxy["env_proxy"] = env_p

    hosts_entries: list[str] = []
    hosts_path = Path("/etc/hosts") if sys.platform == "darwin" else (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "drivers" / "etc" / "hosts")
    try:
        if hosts_path.is_file():
            for raw_line in hosts_path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = raw_line.split("#", 1)[0].strip()
                if not line:
                    continue
                low = re.sub(r"\s+", " ", line.lower())
                if low in ("127.0.0.1 localhost", "::1 localhost", "255.255.255.255 broadcasthost", "fe80::1%lo0 localhost"):
                    continue
                hosts_entries.append(line[:140])
                if len(hosts_entries) >= 25:
                    break
    except Exception:
        pass

    return {"proxy": proxy, "custom_hosts_entries": hosts_entries}


def _extract_office_lock_owner(file_path: Path) -> str | None:
    """Đọc file ẩn ``~$tenfile.xlsx/.docx/.pptx`` (chỉ đọc) để biết ai đang mở tệp Office."""
    name = file_path.name
    if name.startswith("~$"):
        return None
    ext = file_path.suffix.lower()
    candidates: list[Path] = [file_path.with_name(f"~${name}")]
    if ext in (".doc", ".docx") and len(name) > 2:
        candidates.append(file_path.with_name(f"~${name[2:]}"))

    for lock_file in candidates:
        try:
            if not lock_file.is_file():
                continue
            raw = lock_file.read_bytes()[:256]
            if not raw:
                return "(có file khóa ~$ nhưng rỗng)"
            first_len = raw[0]
            if 1 < first_len < len(raw):
                candidate = raw[1 : 1 + first_len].decode("utf-8", errors="ignore").strip()
                if candidate and all(ch.isprintable() for ch in candidate):
                    return candidate
            utf16_matches = re.findall(r"[A-Za-zÀ-ỹ0-9_.@\-\s]{2,40}", raw.decode("utf-16le", errors="ignore"))
            clean_u16 = [m.strip() for m in utf16_matches if len(m.strip()) >= 2]
            if clean_u16:
                return clean_u16[0]
            ascii_matches = re.findall(rb"[A-Za-z0-9_.@\- ]{2,40}", raw)
            if ascii_matches:
                return ascii_matches[0].decode("ascii", errors="ignore").strip()
            return f"(tồn tại file khóa {lock_file.name})"
        except Exception:
            continue
    return None


def _find_processes_holding_file(path_str: str) -> list[str]:
    """Dùng ``lsof`` chỉ đọc trên macOS để biết tiến trình nào đang giữ tệp."""
    if sys.platform != "darwin":
        return []
    out = run_cmd_readonly(["/usr/sbin/lsof", "-F", "pc", "--", path_str], timeout_s=2.5)
    if not out or out.startswith("("):
        return []
    holders: list[str] = []
    cur_pid = ""
    for line in out.splitlines():
        if line.startswith("p"):
            cur_pid = line[1:].strip()
        elif line.startswith("c"):
            cmd = line[1:].strip()
            entry = f"{cmd} (PID {cur_pid})" if cur_pid else cmd
            if entry not in holders:
                holders.append(entry)
    return holders[:6]


def inspect_path_readonly(raw_path: str) -> dict[str, Any]:
    """Kiểm tra tồn tại, quyền đọc POSIX, cờ Gatekeeper quarantine và trạng thái bị khóa của đường dẫn."""
    cleaned = str(raw_path or "").strip().strip('"').strip("'")
    if not cleaned:
        return {"error": "Đường dẫn trống"}
    if len(cleaned) > 520 or cleaned.startswith("/dev/"):
        return {"path": cleaned[:120], "error": "Đường dẫn thiết bị hệ thống không được phép kiểm tra."}

    expanded = os.path.expandvars(os.path.expanduser(cleaned))
    res: dict[str, Any] = {
        "path": expanded,
        "is_network_volume": expanded.startswith("/Volumes/") or expanded.lower().startswith("smb://"),
    }
    try:
        st = os.stat(expanded)
    except OSError as exc:
        err_no = exc.errno
        res.update(
            {
                "exists_or_accessible": False,
                "errno": err_no,
                "winerror": getattr(exc, "winerror", None),
                "error_type": type(exc).__name__,
                "diagnosis": ERRNO_HINTS.get(err_no or 0, str(exc)),
            }
        )
        return res

    is_dir = stat.S_ISDIR(st.st_mode)
    is_file = stat.S_ISREG(st.st_mode)
    res.update(
        {
            "exists_or_accessible": True,
            "kind": "directory" if is_dir else ("file" if is_file else "other"),
            "readonly_attribute": not os.access(expanded, os.W_OK),
            "mode_octal": oct(stat.S_IMODE(st.st_mode)),
            "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        }
    )

    # Kiểm tra cờ Gatekeeper quarantine trên macOS (hay gây lỗi "can't be opened / damaged" với .app/.dmg/.xlsx tải về)
    if hasattr(os, "listxattr"):
        try:
            xattrs = os.listxattr(expanded)
            res["gatekeeper_quarantined"] = "com.apple.quarantine" in xattrs
        except Exception:
            pass

    if is_file:
        p_obj = Path(expanded)
        res["size_mb"] = round(st.st_size / (1024 * 1024), 3)
        holders = _find_processes_holding_file(expanded)
        res["locked_or_open_by_process"] = bool(holders)
        if holders:
            res["holding_processes"] = holders
        office_owner = _extract_office_lock_owner(p_obj)
        if office_owner:
            res["office_lock_owner"] = office_owner
    elif is_dir:
        try:
            with os.scandir(expanded) as it:
                sample = [entry.name for _, entry in zip(range(8), it)]
            res["readable_listing"] = True
            res["sample_entries_count"] = len(sample)
        except OSError as exc:
            res["readable_listing"] = False
            res["errno"] = exc.errno
            res["diagnosis"] = ERRNO_HINTS.get(exc.errno or 0, str(exc))
    return res


def _read_processes_and_smb(proc_filter: str) -> dict[str, Any]:
    if sys.platform != "darwin":
        return {"top_memory_processes": [], "matched_processes": [], "smb_mounts": []}

    ps_out = run_cmd_readonly(["/bin/ps", "-axo", "pid,stat,rss,pcpu,comm"], timeout_s=3.0)
    procs: list[dict[str, Any]] = []
    for line in ps_out.splitlines()[1:]:
        parts = line.strip().split(None, 4)
        if len(parts) < 5:
            continue
        try:
            pid = int(parts[0])
            st_flag = parts[1]
            rss_mb = round(int(parts[2]) / 1024.0, 1)
            cpu_pct = float(parts[3])
            comm = Path(parts[4].strip()).name
        except ValueError:
            continue
        procs.append(
            {
                "pid": pid,
                "name": comm,
                "state": st_flag,
                "uninterruptible_wait": "U" in st_flag,
                "memory_mb": rss_mb,
                "cpu_percent": cpu_pct,
            }
        )

    procs.sort(key=lambda x: x["memory_mb"], reverse=True)
    stuck = [p for p in procs if p["uninterruptible_wait"]][:6]
    matched: list[dict[str, Any]] = []
    if proc_filter:
        low = proc_filter.lower()
        matched = [p for p in procs if low in p["name"].lower()][:8]

    mount_out = run_cmd_readonly(["/sbin/mount", "-t", "smbfs"], timeout_s=2.0)
    smb_mounts = [ln.strip() for ln in mount_out.splitlines() if ln.strip()][:10]

    return {
        "top_memory_processes": procs[:6],
        "uninterruptible_or_hung": stuck,
        "matched_processes": matched,
        "smb_mounts": smb_mounts,
    }


def tool_system_health_check(args: dict[str, Any], _company: dict) -> str:
    proc_filter = _sanitize_filter(args.get("process_name"), max_len=60)
    raw_path = str(args.get("check_path") or "").strip()

    report: dict[str, Any] = {
        "memory_and_uptime": read_memory_and_uptime(),
        "disks": read_disk_space(),
        "network_config": read_proxy_and_hosts(),
        "processes_and_shares": _read_processes_and_smb(proc_filter),
    }
    if raw_path:
        report["path_inspection"] = inspect_path_readonly(raw_path)
    return json.dumps(report, ensure_ascii=False, default=str)


def parse_ips_crash_report(raw_text: str, file_name: str = "") -> dict[str, Any] | None:
    """Phân tích tệp báo cáo lỗi ``.ips`` chuẩn JSON mới của macOS 12–15+ trong ``DiagnosticReports``."""
    lines = (raw_text or "").splitlines()
    if not lines:
        return None
    try:
        header = json.loads(lines[0])
    except Exception:
        return None
    if not isinstance(header, dict):
        return None

    body: dict[str, Any] = {}
    if len(lines) > 1:
        try:
            body = json.loads("\n".join(lines[1:]))
        except Exception:
            body = {}

    exc = body.get("exception") if isinstance(body, dict) else {}
    term = body.get("termination") if isinstance(body, dict) else {}
    proc_name = str(body.get("procName") or header.get("app_name") or header.get("name") or file_name)
    ts = str(header.get("timestamp") or body.get("captureTime") or "")
    summary_parts: list[str] = []
    if isinstance(exc, dict) and (exc.get("type") or exc.get("signal")):
        summary_parts.append(f"exception={exc.get('type', '')} ({exc.get('signal', '')})".strip())
    if isinstance(term, dict) and (term.get("namespace") or term.get("indicator")):
        summary_parts.append(f"termination={term.get('namespace', '')}: {term.get('indicator', '')}".strip())
    asi = body.get("asi") if isinstance(body, dict) else None
    if isinstance(asi, dict):
        for _k, vals in list(asi.items())[:2]:
            if isinstance(vals, list) and vals:
                summary_parts.append(str(vals[0])[:180])

    return {
        "time": ts[:19],
        "source": "DiagnosticReports",
        "level": "Crash/Hang",
        "process": proc_name,
        "bug_type": str(header.get("bug_type") or ""),
        "message": " | ".join(p for p in summary_parts if p) or f"Báo cáo sự cố {file_name}",
    }


def _scan_diagnostic_reports(app_filter: str, since_dt: datetime, max_items: int, extra_dirs: list[Path] | None = None) -> list[dict[str, Any]]:
    dirs = extra_dirs if extra_dirs is not None else [
        Path.home() / "Library" / "Logs" / "DiagnosticReports",
        Path("/Library/Logs/DiagnosticReports"),
    ]
    candidates: list[tuple[float, Path]] = []
    low_kw = app_filter.lower()
    since_ts = since_dt.timestamp()

    for d in dirs:
        if not d.is_dir():
            continue
        try:
            for f in d.iterdir():
                if not f.is_file() or f.suffix.lower() not in (".ips", ".crash", ".hang", ".spin"):
                    continue
                st = f.stat()
                if st.st_mtime < since_ts:
                    continue
                if low_kw and low_kw not in f.name.lower():
                    continue
                candidates.append((st.st_mtime, f))
        except Exception:
            continue

    candidates.sort(key=lambda x: x[0], reverse=True)
    events: list[dict[str, Any]] = []
    for _mtime, fpath in candidates[:max_items]:
        try:
            raw = fpath.read_text(encoding="utf-8", errors="replace")[:35_000]
            parsed = parse_ips_crash_report(raw, fpath.name)
            if parsed:
                events.append(parsed)
            else:
                events.append(
                    {
                        "time": datetime.fromtimestamp(fpath.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                        "source": "DiagnosticReports",
                        "level": "Crash/Hang",
                        "process": fpath.stem.split("-")[0],
                        "message": raw.splitlines()[0][:260] if raw else fpath.name,
                    }
                )
        except Exception:
            continue
    return events


def tool_app_event_logs(args: dict[str, Any], _company: dict) -> str:
    """Đọc báo cáo crash/hang trong DiagnosticReports và Unified Log lỗi gần đây trên macOS."""
    app_filter = _sanitize_filter(args.get("app_name") or args.get("keyword"), max_len=50)
    try:
        minutes = max(5, min(int(args.get("minutes", 180)), 10080))
    except (TypeError, ValueError):
        minutes = 180
    try:
        max_events = max(1, min(int(args.get("max_events", 10)), 20))
    except (TypeError, ValueError):
        max_events = 10

    since_dt = datetime.now() - timedelta(minutes=minutes)
    events = _scan_diagnostic_reports(app_filter, since_dt, max_events)

    if sys.platform == "darwin" and len(events) < max_events:
        # Truy vấn nhanh Unified Log cho các thông điệp mức fault/error (giới hạn thời gian ngắn để không chậm)
        log_mins = min(minutes, 45)
        if app_filter:
            # app_filter đã được _sanitize_filter loại bỏ hoàn toàn dấu nháy / ký tự đặc biệt
            pred = f'messageType >= 16 AND (process CONTAINS[c] "{app_filter}" OR eventMessage CONTAINS[c] "{app_filter}")'
        else:
            pred = "messageType == 17"  # Fault
        raw_log = run_cmd_readonly(
            ["/usr/bin/log", "show", "--style", "compact", "--last", f"{log_mins}m", "--predicate", pred],
            timeout_s=4.5,
        )
        if raw_log and not raw_log.startswith("("):
            lines = [ln.strip() for ln in raw_log.splitlines() if ln.strip() and not ln.startswith("Timestamp")]
            for ln in lines[-(max_events - len(events)) :]:
                events.append(
                    {
                        "time": ln[:19],
                        "source": "UnifiedLog",
                        "level": "Error/Fault",
                        "message": ln[20:360].strip() if len(ln) > 20 else ln[:360],
                    }
                )

    return json.dumps(
        {
            "query_window_minutes": minutes,
            "filter": app_filter,
            "matched_count": len(events),
            "events": events,
        },
        ensure_ascii=False,
    )


def parse_launchctl_list(raw: str, search_filter: str = "") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Phân tích ``launchctl list`` -> ``(core_services, matched_services)``."""
    core_keywords = ("cups", "smb", "mdns", "microsoft", "update", "vpn", "forti", "wireguard", "tailscale", "netbird", "aiscreenhelper")
    low_search = (search_filter or "").strip().lower()
    core: list[dict[str, Any]] = []
    matched: list[dict[str, Any]] = []

    for line in (raw or "").splitlines()[1:]:
        parts = line.strip().split(None, 2)
        if len(parts) < 3:
            continue
        pid_s, status_s, label = parts[0], parts[1], parts[2].strip()
        running = pid_s != "-" and pid_s.isdigit()
        item = {
            "Label": label,
            "PID": int(pid_s) if running else None,
            "Status": "Running" if running else f"Idle/Stopped (exit={status_s})",
        }
        low_lbl = label.lower()
        if any(k in low_lbl for k in core_keywords) and len(core) < 15:
            core.append(item)
        if low_search and low_search in low_lbl and len(matched) < 18:
            matched.append(item)
    return core, matched


def tool_service_status(args: dict[str, Any], _company: dict) -> str:
    svc_filter = _sanitize_filter(args.get("search"), max_len=60)
    raw = run_cmd_readonly(["/bin/launchctl", "list"], timeout_s=4.0) if sys.platform == "darwin" else ""
    cups_raw = run_cmd_readonly(["/usr/bin/lpstat", "-r"], timeout_s=2.0) if sys.platform == "darwin" else ""
    core, matched = parse_launchctl_list(raw, svc_filter)
    if cups_raw:
        core.insert(
            0,
            {
                "Label": "org.cups.cupsd",
                "PID": None,
                "Status": "Running" if "is running" in cups_raw.lower() else "Stopped",
            },
        )
    return json.dumps(
        {
            "filter": svc_filter,
            "matched_services": matched,
            "core_services": core,
        },
        ensure_ascii=False,
    )
