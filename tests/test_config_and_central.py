from __future__ import annotations

import json
from pathlib import Path
import plistlib

import yaml

from screenhelper.central import build_manifest, sync_central
from screenhelper.config import load_company_profile, load_config
from scripts.embed_mac_config import embed_into_app, emit_version_json


def test_client_first_config_priority_and_fast_llm_inheritance(tmp_path: Path):
    central_dir = tmp_path / "central_cache"
    central_dir.mkdir()
    (central_dir / "config_override.yaml").write_text(
        yaml.safe_dump(
            {
                "llm": {"base_url": "http://central:8000/v1", "api_key": "central-key", "model": "qwen-central"},
                "ui": {"allow_local_settings": False},
            }
        ),
        encoding="utf-8",
    )

    app_cfg = tmp_path / "app_config.yaml"
    app_cfg.write_text(
        yaml.safe_dump(
            {
                "llm": {"base_url": "http://app:8000/v1", "api_key": "app-key", "fast_model": "qwen-fast"},
            }
        ),
        encoding="utf-8",
    )

    user_cfg = tmp_path / "user_config.yaml"
    user_cfg.write_text(
        yaml.safe_dump(
            {
                "llm": {"base_url": "http://user:8000/v1/"},
            }
        ),
        encoding="utf-8",
    )

    cfg = load_config(app_config=app_cfg, central_dir=central_dir, user_config=user_cfg, env={})
    assert cfg.llm["base_url"] == "http://user:8000/v1"
    assert cfg.llm["api_key"] == "app-key"
    assert cfg.llm["model"] == "qwen-central"
    assert cfg.get("ui.hotkey") == "cmd+shift+space"

    fp = cfg.fast_llm_params()
    assert fp["base_url"] == "http://user:8000/v1"
    assert fp["api_key"] == "app-key"
    assert fp["model"] == "qwen-fast"

    cp = load_company_profile(central_dir=central_dir, local_app_dir=tmp_path, local_user_dir=tmp_path)
    assert isinstance(cp, dict)


def test_sync_central_from_folder_blocks_traversal(tmp_path: Path):
    src = tmp_path / "share_central"
    (src / "knowledge").mkdir(parents=True)
    (src / "knowledge" / "smb.md").write_text("# Hướng dẫn SMB Finder", encoding="utf-8")
    (src / "evil.exe").write_bytes(b"MZ")
    manifest = build_manifest(src)
    assert "knowledge/smb.md" in manifest["files"]
    assert "evil.exe" not in manifest["files"]
    manifest["files"].append("../outside.md")
    (src / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    cache = tmp_path / "cache"
    ok, msg = sync_central([str(src)], cache=cache)
    assert ok is True
    assert "1 file" in msg
    assert (cache / "knowledge" / "smb.md").is_file()
    assert not (tmp_path / "outside.md").exists()


def test_embed_mac_config_into_app_bundle_and_emit_version_json(tmp_path: Path, capsys):
    app_bundle = tmp_path / "AI Screen Helper.app"
    (app_bundle / "Contents" / "Resources").mkdir(parents=True)
    (app_bundle / "Contents" / "MacOS").mkdir(parents=True)
    info_plist = app_bundle / "Contents" / "Info.plist"
    info_plist.write_bytes(plistlib.dumps({"CFBundleShortVersionString": "0.0.1", "CFBundleVersion": "0.0.1"}))

    secret_cfg = tmp_path / "secret.yaml"
    secret_cfg.write_text(
        yaml.safe_dump({"llm": {"base_url": "http://192.168.10.65:8000/v1", "api_key": "SUPER_SECRET_KEY_999"}}),
        encoding="utf-8",
    )

    embed_into_app(
        app_bundle=app_bundle,
        version="0.1.2",
        config_path=secret_cfg,
        lock_local_settings=True,
        update_url="http://192.168.10.65:7020/updates/mac/",
    )
    printed = capsys.readouterr().out
    assert "SUPER_SECRET_KEY_999" not in printed
    assert "lock_local_settings=True" in printed

    embedded = yaml.safe_load((app_bundle / "Contents" / "Resources" / "config.yaml").read_text(encoding="utf-8"))
    assert embedded["ui"]["allow_local_settings"] is False
    assert embedded["update"]["feed_url"] == "http://192.168.10.65:7020/updates/mac/"
    assert (app_bundle / "Contents" / "Resources" / "app_version.txt").read_text(encoding="utf-8").strip() == "0.1.2"
    plist_after = plistlib.loads(info_plist.read_bytes())
    assert plist_after["CFBundleShortVersionString"] == "0.1.2"

    dummy_zip = tmp_path / "AIScreenHelper-macOS-arm64.zip"
    dummy_zip.write_bytes(b"PK\x03\x04dummy-mac-bundle")
    out_json = tmp_path / "version.json"
    emit_version_json(dummy_zip, out_json, version="0.1.2", notes="Bản Mac đầu tiên")
    vdata = json.loads(out_json.read_text(encoding="utf-8"))
    assert vdata["version"] == "0.1.2"
    assert vdata["package"] == "AIScreenHelper-macOS-arm64.zip"
    assert len(vdata["sha256"]) == 64
