"""Đọc cấu hình theo mô hình Ưu tiên Máy trạm (Client-First) cho macOS, giữ Cấu hình Tập trung làm hướng thứ 2:

Thứ tự ghi đè từ thấp → cao:
1. ``DEFAULTS`` trong code
2. ``central_cache/config_override.yaml`` (Hướng 2 — Cấu hình tập trung từ HTTP/SMB Share, khi khai báo ``central.sources``)
3. ``config.yaml`` nhúng trong ``AI Screen Helper.app/Contents/Resources/`` (hoặc thư mục app khi chạy source)
4. ``~/Library/Application Support/AIScreenHelper/config.yaml`` (Hướng 1b — Lưu từ hộp thoại "Cấu hình kết nối AI..." — **ƯU TIÊN CAO NHẤT**)
5. Biến môi trường ``SCREENHELPER_BASE_URL`` / ``SCREENHELPER_API_KEY`` / ``SCREENHELPER_MODEL`` / ``SCREENHELPER_UPDATE_URL``
"""
from __future__ import annotations

import copy
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

APP_NAME = "AIScreenHelper"
APP_DISPLAY_NAME = "AI Screen Helper"
BUNDLE_IDENTIFIER = "vn.anhkhuewatch.aiscreenhelper"
BASE_VERSION = "0.1.0"


def bundle_root() -> Path | None:
    """Trả về đường dẫn gói ``.app`` nếu đang chạy từ bản đóng gói macOS ``.../AI Screen Helper.app/Contents/MacOS/...``."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    # .../AI Screen Helper.app/Contents/MacOS/AIScreenHelper
    for parent in exe.parents:
        if parent.suffix.lower() == ".app":
            return parent
    return None


def _candidate_bundle_dirs() -> list[Path]:
    dirs: list[Path] = []
    broot = bundle_root()
    if broot is not None:
        res = broot / "Contents" / "Resources"
        macos = broot / "Contents" / "MacOS"
        if res.is_dir():
            dirs.append(res)
        if macos.is_dir():
            dirs.append(macos)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if exe_dir not in dirs:
            dirs.append(exe_dir)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        mp = Path(meipass)
        if mp not in dirs:
            dirs.append(mp)
    return dirs


def _resolve_app_version() -> str:
    if getattr(sys, "frozen", False):
        for d in _candidate_bundle_dirs():
            vfile = d / "app_version.txt"
            if vfile.is_file():
                try:
                    val = vfile.read_text(encoding="utf-8").strip()
                    if val:
                        return val
                except Exception:
                    pass
    return BASE_VERSION


APP_VERSION = _resolve_app_version()

DEFAULTS: dict[str, Any] = {
    "llm": {
        "base_url": "http://localhost:8000/v1",
        "api_key": "",
        "model": "qwen3.5-9b",
        "timeout_s": 90,
        "temperature": 0.15,
        "max_tokens": 1500,
        "tools_mode": "auto",  # auto | native | prefetch
        "max_tool_rounds": 4,
        "verify_tls": True,
        "extra_body": {},
        "fast_model": "",
        "fast_base_url": "",
        "fast_api_key": "",
        "fast_timeout_s": 12,
        "fast_temperature": 0.2,
        "fast_max_tokens": 220,
        "fast_extra_body": {},
    },
    "capture": {
        "max_image_side": 1600,
        "full_image_side": 1280,
        "send_full_screen": True,
        "ax_timeout_s": 1.2,
        "uia_timeout_s": 1.2,  # tương thích cấu hình chung với bản Windows
        "max_screen_text_chars": 3000,
    },
    "central": {
        "sources": [],
        "refresh_minutes": 15,
        "sync_on_startup": True,
    },
    "update": {
        "feed_url": "",
        "username": "",
        "password": "",
        "check_on_startup": True,
        "check_interval_minutes": 30,
        "auto_download": True,
    },
    "ui": {
        "hotkey": "cmd+shift+space",
        "bubble_size": 46,
        "watch_errors": True,
        "panel_width": 416,
        "panel_height": 548,
        "allow_local_settings": True,
        "suggest_with_ai": "auto",
    },
    "grounding": {
        "enabled": True,
        "coord_mode": "auto",
        "show_seconds": 8,
    },
    "it": {
        "contact": "Bộ phận IT Helpdesk",
        "email": "helpdesk@anhkhuewatch.com.vn",
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        for d in _candidate_bundle_dirs():
            if (d / "config.yaml").is_file():
                return d
        broot = bundle_root()
        if broot is not None and (broot / "Contents" / "Resources").is_dir():
            return broot / "Contents" / "Resources"
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_dir() -> Path:
    broot = bundle_root()
    if broot is not None and (broot / "Contents" / "Resources").is_dir():
        return broot / "Contents" / "Resources"
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) if base else app_dir()


def user_data_dir() -> Path:
    override = os.environ.get("SCREENHELPER_USER_DATA_DIR")
    if override:
        p = Path(override)
    elif sys.platform == "darwin":
        p = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        # Khi chạy pytest trên máy phát triển không phải macOS -> tách riêng, không đụng %LOCALAPPDATA%\AIScreenHelper
        p = Path.home() / ".aiscreenhelper_mac"
    p.mkdir(parents=True, exist_ok=True)
    return p


def user_log_dir() -> Path:
    override = os.environ.get("SCREENHELPER_USER_DATA_DIR")
    if override or sys.platform != "darwin":
        p = user_data_dir() / "logs"
    else:
        p = Path.home() / "Library" / "Logs" / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def central_cache_dir() -> Path:
    p = user_data_dir() / "central_cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _read_yaml(path: Path) -> dict:
    try:
        if path.is_file():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


@dataclass
class Config:
    raw: dict = field(default_factory=lambda: copy.deepcopy(DEFAULTS))
    sources_loaded: list[str] = field(default_factory=list)

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.raw
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    @property
    def llm(self) -> dict:
        return self.raw["llm"]

    def fast_llm_params(self) -> dict[str, Any]:
        """Tham số đã phân giải cho model nhanh (tự kế thừa từ cấu hình chính nếu để trống)."""
        l = self.raw["llm"]
        fast_url = str(l.get("fast_base_url") or "").strip() or str(l.get("base_url") or "http://localhost:8000/v1")
        fast_key = str(l.get("fast_api_key") or "").strip() or str(l.get("api_key") or "")
        fast_model = str(l.get("fast_model") or "").strip() or str(l.get("model") or "qwen3.5-9b")
        return {
            "base_url": fast_url.rstrip("/"),
            "api_key": fast_key,
            "model": fast_model,
            "timeout_s": float(l.get("fast_timeout_s", 12)),
            "temperature": float(l.get("fast_temperature", 0.2)),
            "max_tokens": int(l.get("fast_max_tokens", 220)),
            "verify_tls": bool(l.get("verify_tls", True)),
            "extra_body": l.get("fast_extra_body") if l.get("fast_extra_body") is not None else (l.get("extra_body") or {}),
        }


def _strip_untouched_defaults(app_data: dict, has_central: bool) -> dict:
    if not has_central or not app_data:
        return app_data
    cleaned = copy.deepcopy(app_data)
    llm = cleaned.get("llm")
    if isinstance(llm, dict):
        if llm.get("api_key") == "":
            llm.pop("api_key", None)
        if llm.get("base_url") == DEFAULTS["llm"]["base_url"]:
            llm.pop("base_url", None)
    return cleaned


def load_config(
    app_config: Path | None = None,
    central_dir: Path | None = None,
    user_config: Path | None = None,
    env: dict | None = None,
) -> Config:
    env = os.environ if env is None else env
    cfg = Config()
    c_dir = central_dir or central_cache_dir()

    central_path = c_dir / "config_override.yaml"
    app_path = Path(app_config or (app_dir() / "config.yaml"))
    user_path = Path(user_config or (user_data_dir() / "config.yaml"))

    central_data = _read_yaml(central_path)
    app_data = _read_yaml(app_path)
    user_data = _read_yaml(user_path)

    if central_data:
        cfg.raw = deep_merge(cfg.raw, central_data)
        cfg.sources_loaded.append(str(central_path))
    if app_data:
        cfg.raw = deep_merge(cfg.raw, _strip_untouched_defaults(app_data, has_central=bool(central_data)))
        cfg.sources_loaded.append(str(app_path))
    if user_data:
        cfg.raw = deep_merge(cfg.raw, user_data)
        cfg.sources_loaded.append(str(user_path))

    if env.get("SCREENHELPER_CENTRAL"):
        sep = ";" if ";" in env["SCREENHELPER_CENTRAL"] else ","
        extra = [s.strip() for s in env["SCREENHELPER_CENTRAL"].split(sep) if s.strip()]
        if extra:
            cfg.raw["central"]["sources"] = extra + [
                s for s in cfg.raw["central"].get("sources", []) if s not in extra
            ]
    if env.get("SCREENHELPER_BASE_URL"):
        cfg.raw["llm"]["base_url"] = env["SCREENHELPER_BASE_URL"]
    if env.get("SCREENHELPER_API_KEY"):
        cfg.raw["llm"]["api_key"] = env["SCREENHELPER_API_KEY"]
    if env.get("SCREENHELPER_MODEL"):
        cfg.raw["llm"]["model"] = env["SCREENHELPER_MODEL"]
    if env.get("SCREENHELPER_UPDATE_URL"):
        cfg.raw["update"]["feed_url"] = env["SCREENHELPER_UPDATE_URL"]
    if env.get("SCREENHELPER_UPDATE_USER"):
        cfg.raw["update"]["username"] = env["SCREENHELPER_UPDATE_USER"]
    if env.get("SCREENHELPER_UPDATE_PASSWORD"):
        cfg.raw["update"]["password"] = env["SCREENHELPER_UPDATE_PASSWORD"]

    # Nếu nguồn tập trung dùng chung config_override.yaml của Windows có hotkey ctrl+alt+space, vẫn hỗ trợ hoặc chuẩn hóa
    cfg.raw["llm"]["base_url"] = str(cfg.raw["llm"]["base_url"]).rstrip("/")
    return cfg


def load_company_profile(
    central_dir: Path | None = None,
    local_app_dir: Path | None = None,
    local_user_dir: Path | None = None,
) -> dict:
    merged: dict = {}
    for base in [
        central_dir or central_cache_dir(),
        local_app_dir or app_dir(),
        local_user_dir or user_data_dir(),
    ]:
        data = _read_yaml(Path(base) / "company_profile.yaml")
        if data:
            merged = deep_merge(merged, data)
    return merged
