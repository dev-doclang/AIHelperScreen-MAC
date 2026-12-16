"""Chạy các lệnh chẩn đoán hệ thống macOS CHỈ ĐỌC bằng quyền user thường.

Tuyệt đối KHÔNG dùng ``sudo``, không dùng ``shell=True``, không nối chuỗi shell từ tham số bên ngoài.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
import os
import socket
import subprocess
import sys
import time
from typing import Any

log = logging.getLogger(__name__)

MAX_TOOL_OUTPUT_CHARS = 3800


def run_cmd_readonly(
    argv: list[str],
    timeout_s: float = 6.0,
    env_vars: dict[str, str] | None = None,
) -> str:
    """Thực thi lệnh hệ thống chỉ đọc qua mảng ``argv`` (không qua shell)."""
    if not argv:
        return ""
    if any(PathPart.lower() in ("sudo", "/usr/bin/sudo", "su") for PathPart in argv[:2]):
        raise PermissionError("Cấm sử dụng sudo/su trong công cụ chẩn đoán chỉ đọc.")
    if sys.platform != "darwin":
        return ""

    proc_env = os.environ.copy()
    proc_env["LC_ALL"] = "en_US.UTF-8"
    if env_vars:
        for k, v in env_vars.items():
            proc_env[str(k)] = str(v or "").replace("\x00", "")

    try:
        cp = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            env=proc_env,
        )
        out = (cp.stdout or "").strip()
        if not out and cp.stderr:
            out = f"(stderr) {cp.stderr.strip()}"
        return out[:MAX_TOOL_OUTPUT_CHARS]
    except subprocess.TimeoutExpired:
        return "(quá thời gian chờ chẩn đoán)"
    except Exception as e:
        return f"(không chạy được lệnh chẩn đoán: {e})"


def validate_port(raw: Any) -> int | None:
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    try:
        p = int(raw)
    except (TypeError, ValueError):
        return None
    if 1 <= p <= 65535:
        return p
    return None


def tcp_check(host: str, port: int, timeout_s: float = 2.0) -> tuple[bool, float]:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True, round((time.perf_counter() - t0) * 1000, 1)
    except Exception:
        return False, round((time.perf_counter() - t0) * 1000, 1)


def tcp_check_many(host: str, ports: list[int], timeout_s: float = 1.5) -> dict[str, dict[str, Any]]:
    """Kiểm tra song song nhiều cổng TCP trên một máy chủ để phản hồi nhanh dưới ~1.5s."""
    clean_ports: list[int] = []
    for p in ports:
        vp = validate_port(p)
        if vp is not None and vp not in clean_ports:
            clean_ports.append(vp)
    if not clean_ports:
        return {}

    results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(6, len(clean_ports))) as pool:
        futs = {p: pool.submit(tcp_check, host, p, timeout_s) for p in clean_ports}
        for p, fut in futs.items():
            ok, ms = fut.result()
            results[str(p)] = {"open": ok, "latency_ms": ms}
    return results


def dns_resolve(host: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, None)
        return sorted({info[4][0] for info in infos})[:8]
    except Exception:
        return []
