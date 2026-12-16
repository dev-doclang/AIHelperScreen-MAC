from __future__ import annotations

import json
from pathlib import Path

import pytest

from screenhelper.tools.registry import (
    _interpret_host_probe,
    execute_tool,
    parse_target_endpoint,
    validate_hostname,
)
from screenhelper.tools.system_diagnostics import (
    inspect_path_readonly,
    parse_ips_crash_report,
    parse_launchctl_list,
    parse_scutil_proxy,
    parse_vm_stat,
)


def test_parse_target_endpoint_supports_smb_unc_sql_and_blocks_injection():
    assert parse_target_endpoint("smb://thanhdt@filesrv01.corp.local/ketoan/baocao.xlsx") == (
        "filesrv01.corp.local",
        445,
        "share=ketoan",
    )
    assert parse_target_endpoint("afp://nas01.local/design") == ("nas01.local", 548, "")
    assert parse_target_endpoint(r"\\filesrv01\ketoan\baocao.xlsx") == ("filesrv01", 445, "share=ketoan")
    assert parse_target_endpoint(r"AKSG-SQL0\SQLEXPRESS") == ("AKSG-SQL0", 1433, "instance=SQLEXPRESS")
    assert parse_target_endpoint("https://erp.anhkhuewatch.com.vn:8443/login") == ("erp.anhkhuewatch.com.vn", 8443, "")

    for bad in ["127.0.0.1; rm -rf /", "$(whoami)", "evil..host", "smb://evil;id/share"]:
        with pytest.raises(ValueError):
            parse_target_endpoint(bad)
    with pytest.raises(ValueError):
        validate_hostname("bad host")


def test_interpret_host_probe_falsifies_vpn_and_network_hypotheses():
    msg_open = _interpret_host_probe(
        "filesrv01",
        ["192.168.10.20"],
        ping_ok=True,
        tcp_ports={"445": {"open": True, "latency_ms": 1.1}},
        explicit_ports=[445],
        on_corp_lan=True,
    )
    assert "LOẠI TRỪ hoàn toàn lỗi mạng/VPN" in msg_open

    msg_closed = _interpret_host_probe(
        "AKSG-SQL0",
        ["192.168.10.21"],
        ping_ok=True,
        tcp_ports={"1433": {"open": False, "latency_ms": 15.0}},
        explicit_ports=[1433],
        on_corp_lan=True,
    )
    assert "KHÔNG PHẢI lỗi mất mạng hay VPN" in msg_closed


def test_macos_vm_stat_proxy_ips_crash_and_launchctl_parsers():
    vm_raw = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               65536.
Pages active:                            262144.
Pages inactive:                          131072.
Pages speculative:                         4096.
Pages throttled:                              0.
Pages wired down:                        131072.
Pages purgeable:                          16384.
Pages occupied by compressor:             65536.
"""
    mem = parse_vm_stat(vm_raw, total_bytes=16 * (1024**3))
    assert mem["ram_total_gb"] == 16.0
    assert mem["ram_available_gb"] > 2.0
    assert mem["high_memory_pressure"] is False

    proxy_raw = "<dictionary> {\n  HTTPEnable : 1\n  HTTPPort : 8080\n  HTTPProxy : 192.168.10.9\n}\n"
    p = parse_scutil_proxy(proxy_raw)
    assert p["proxy_enabled"] is True
    assert p["proxy_server"] == "192.168.10.9:8080"

    ips_sample = (
        '{"app_name":"Microsoft Excel","timestamp":"2026-12-16 10:22:31.00 +0700","bug_type":"309"}\n'
        '{"procName":"Microsoft Excel","exception":{"type":"EXC_BAD_ACCESS","signal":"SIGSEGV"},'
        '"termination":{"namespace":"SIGNAL","indicator":"Segmentation fault: 11"}}'
    )
    crash = parse_ips_crash_report(ips_sample, "Microsoft Excel-2026-12-16.ips")
    assert crash is not None
    assert crash["process"] == "Microsoft Excel"
    assert "EXC_BAD_ACCESS" in crash["message"]

    lctl_raw = "PID\tStatus\tLabel\n-\t0\tcom.apple.Finder\n512\t0\tcom.microsoft.update.agent\n-\t78\tcom.fortinet.forticlient.vpn\n"
    core, matched = parse_launchctl_list(lctl_raw, "forti")
    assert len(core) == 2
    assert len(matched) == 1 and matched[0]["Label"] == "com.fortinet.forticlient.vpn"


def test_inspect_path_readonly_detects_office_lock_owner_and_missing(tmp_path: Path):
    xlsx = tmp_path / "BaoCaoMac.xlsx"
    xlsx.write_bytes(b"PK\x03\x04dummy")
    owner = "TranThiB"
    (tmp_path / "~$BaoCaoMac.xlsx").write_bytes(bytes([len(owner)]) + owner.encode("ascii") + b"\x00" * 24)

    info = inspect_path_readonly(str(xlsx))
    assert info["exists_or_accessible"] is True
    assert info["office_lock_owner"] == "TranThiB"

    missing = inspect_path_readonly(str(tmp_path / "KhongCoFile.docx"))
    assert missing["exists_or_accessible"] is False
    assert missing["errno"] == 2

    health = json.loads(execute_tool("system_health_check", json.dumps({"check_path": str(xlsx)})))
    assert health["path_inspection"]["office_lock_owner"] == "TranThiB"
    assert len(health["disks"]) >= 1


def test_codebase_never_uses_sudo_or_disk_screencapture():
    root = Path(__file__).resolve().parent.parent / "screenhelper"
    for py_file in root.rglob("*.py"):
        src = py_file.read_text(encoding="utf-8")
        low = src.lower()
        assert "with administrator privileges" not in low, f"Phát hiện nâng quyền AppleScript trong {py_file}"
        assert '"/usr/bin/sudo"' not in low or "cấm sử dụng sudo" in low, f"Phát hiện gọi sudo trong {py_file}"
        assert "/usr/sbin/screencapture" not in low, f"Phát hiện screencapture ghi đĩa trong {py_file}"
