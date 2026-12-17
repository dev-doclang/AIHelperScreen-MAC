"""Nhúng cấu hình kết nối + phiên bản vào ``AI Screen Helper.app/Contents/Resources`` TRƯỚC khi ký codesign,
và xuất ``release/version.json`` sau khi đóng gói ``.zip``.

Tuyệt đối KHÔNG in API key ra màn hình log.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import sys

import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from screenhelper.config import APP_VERSION, DEFAULTS, deep_merge  # noqa: E402


def _read_yaml(path: Path) -> dict:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            blk = f.read(1024 * 1024)
            if not blk:
                break
            h.update(blk)
    return h.hexdigest().lower()


def embed_into_app(
    app_bundle: Path,
    version: str,
    config_path: Path | None,
    lock_local_settings: bool,
    update_url: str = "",
    update_user: str = "",
    update_password: str = "",
) -> None:
    res_dir = app_bundle / "Contents" / "Resources"
    if not res_dir.is_dir():
        raise FileNotFoundError(f"Không tìm thấy Contents/Resources trong {app_bundle}")

    merged = deep_merge({}, DEFAULTS)
    source_desc = "mặc định"
    if config_path and config_path.is_file():
        merged = deep_merge(merged, _read_yaml(config_path))
        source_desc = str(config_path)

    if lock_local_settings:
        merged["ui"]["allow_local_settings"] = False
    if update_url.strip():
        merged["update"]["feed_url"] = update_url.strip()
    if update_user.strip():
        merged["update"]["username"] = update_user.strip()
    if update_password:
        merged["update"]["password"] = update_password

    # Nếu file config nguồn từ máy Windows có hotkey ctrl+alt+space, tự giữ hoặc chuẩn hóa nếu trống
    if not str(merged.get("ui", {}).get("hotkey") or "").strip():
        merged["ui"]["hotkey"] = "cmd+shift+space"

    (res_dir / "config.yaml").write_text(
        yaml.safe_dump(merged, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    (res_dir / "app_version.txt").write_text(version.strip() + "\n", encoding="utf-8")

    # Đồng bộ số phiên bản trong Contents/Info.plist
    info_plist = app_bundle / "Contents" / "Info.plist"
    if info_plist.is_file():
        data = plistlib.loads(info_plist.read_bytes())
        data["CFBundleShortVersionString"] = version.strip()
        data["CFBundleVersion"] = version.strip()
        info_plist.write_bytes(plistlib.dumps(data))

    llm = merged.get("llm") or {}
    print(
        f"Đã nhúng cấu hình vào {app_bundle.name} (version={version}, source={source_desc}, "
        f"has_url={bool(llm.get('base_url'))}, has_api_key={bool(llm.get('api_key'))}, "
        f"has_fast_model={bool(llm.get('fast_model'))}, lock_local_settings={not merged['ui'].get('allow_local_settings', True)})"
    )


def emit_version_json(
    zip_path: Path,
    out_json: Path,
    version: str,
    notes: str = "",
    overwrite_config: bool = False,
) -> None:
    if not zip_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy gói zip: {zip_path}")
    sha = _sha256_file(zip_path)
    meta = {
        "version": version.strip(),
        "package": zip_path.name,
        "sha256": sha,
        "notes": notes.strip(),
        "overwrite_config": bool(overwrite_config),
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Đã xuất metadata cập nhật: {out_json} (sha256={sha[:12]}...)")


def main() -> int:
    ap = argparse.ArgumentParser(description="Embed config into macOS .app bundle or emit version.json")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_emb = sub.add_parser("embed")
    p_emb.add_argument("--app", required=True, help="Đường dẫn tới AI Screen Helper.app")
    p_emb.add_argument("--version", default=APP_VERSION)
    p_emb.add_argument("--config", default="")
    p_emb.add_argument("--lock-local-settings", action="store_true")
    p_emb.add_argument("--update-url", default="")
    p_emb.add_argument("--update-user", default="")
    p_emb.add_argument("--update-password", default="")

    p_ver = sub.add_parser("version-json")
    p_ver.add_argument("--zip", required=True, help="Đường dẫn gói AIScreenHelper-macOS-arm64.zip")
    p_ver.add_argument("--out", required=True, help="Đường dẫn xuất version.json")
    p_ver.add_argument("--version", default=APP_VERSION)
    p_ver.add_argument("--notes", default="")
    p_ver.add_argument("--overwrite-config", action="store_true")

    args = ap.parse_args()
    if args.cmd == "embed":
        cfg_p = Path(args.config).expanduser() if args.config else None
        embed_into_app(
            app_bundle=Path(args.app),
            version=args.version,
            config_path=cfg_p,
            lock_local_settings=args.lock_local_settings,
            update_url=args.update_url,
            update_user=args.update_user,
            update_password=args.update_password,
        )
    elif args.cmd == "version-json":
        emit_version_json(
            zip_path=Path(args.zip),
            out_json=Path(args.out),
            version=args.version,
            notes=args.notes,
            overwrite_config=args.overwrite_config,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
