from __future__ import annotations

import hashlib
import json
from pathlib import Path
import plistlib
import types
import urllib.parse
import zipfile

import pytest

from screenhelper import updater
from screenhelper.brain import ticket as ticket_mod
from screenhelper.brain.suggestions import QUICK_ERROR_PROMPT
from screenhelper.brain.ticket import (
    DEFAULT_IT_EMAIL,
    build_it_ticket,
    build_it_ticket_subject,
    build_mailto_url,
    open_outlook_draft,
)
from screenhelper.capture.ax import WindowInfo
from screenhelper.capture.snapshot import Snapshot
from screenhelper.config import Config, DEFAULTS, deep_merge
from screenhelper.env.discovery import EnvProfile, OsInfo
from screenhelper.ui.tray import is_autostart_enabled, launch_agent_plist_path, set_autostart
from screenhelper.updater import (
    build_macos_update_script,
    cleanup_applied_updates,
    fetch_update_info,
    is_newer_version,
    safe_extract_zip,
    stage_update,
)


def test_macos_it_ticket_format_and_safe_applescript_env_passing(monkeypatch):
    env = EnvProfile(os=OsInfo(version="macos15", product_version="15.3", codename="Sequoia", computer_name="Mac-KeToan01"))
    err = WindowInfo(
        hwnd=9,
        title="Finder",
        class_name="AXSheet",
        process_name="Finder",
        rect=None,
        texts=["There was a problem connecting to smb://filesrv01"],
        error_score=5,
    )
    snap = Snapshot(window=err, error_dialogs=[err])

    subj = build_it_ticket_subject(snapshot=snap, hostname="Mac-KeToan01")
    assert "Mac-KeToan01" in subj

    body = build_it_ticket(
        env=env,
        snapshot=snap,
        user_question=QUICK_ERROR_PROMPT,
        ai_summary="Cổng 445 bị từ chối quyền.",
        it_contact="Bộ phận IT Helpdesk",
    )
    assert body.startswith("Kính gửi Bộ phận IT Helpdesk,")
    assert "Chủ động gọi tool chẩn đoán" not in body
    assert "smb://filesrv01" in body
    assert "Xin chân thành cảm ơn." in body

    uri = build_mailto_url(DEFAULT_IT_EMAIL, subj, body + ("x" * 5000), max_url_len=2000)
    assert len(uri) <= 2000
    assert "⌘+V" in urllib.parse.unquote(uri)

    # Giả lập chạy trên macOS có cài Microsoft Outlook.app -> truyền dữ liệu qua env_vars của osascript, không nối chuỗi
    captured: dict = {}
    monkeypatch.setattr(ticket_mod.sys, "platform", "darwin")
    monkeypatch.setattr(ticket_mod.Path, "is_dir", lambda self: str(self).endswith("Microsoft Outlook.app"))

    def fake_run(argv, **kw):
        captured["argv"] = argv
        captured["env"] = kw.get("env") or {}
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(ticket_mod.subprocess, "run", fake_run)
    method, msg = open_outlook_draft(DEFAULT_IT_EMAIL, 'Subj "test"', 'Body "line"')
    assert method == "outlook_mac"
    assert DEFAULT_IT_EMAIL in msg
    assert captured["argv"][0] == "/usr/bin/osascript"
    assert captured["env"]["SH_MAIL_TO"] == DEFAULT_IT_EMAIL
    assert captured["env"]["SH_MAIL_SUBJ"] == 'Subj "test"'


def test_launch_agent_autostart_plist(tmp_path: Path):
    assert is_autostart_enabled(home_dir=tmp_path) is False
    assert set_autostart(True, home_dir=tmp_path, program_args=["/Users/test/Applications/AI Screen Helper.app/Contents/MacOS/AIScreenHelper"]) is True
    p = launch_agent_plist_path(home_dir=tmp_path)
    assert p.is_file()
    data = plistlib.loads(p.read_bytes())
    assert data["RunAtLoad"] is True
    assert data["Label"] == "vn.anhkhuewatch.aiscreenhelper"
    assert is_autostart_enabled(home_dir=tmp_path) is True
    assert set_autostart(False, home_dir=tmp_path) is True
    assert is_autostart_enabled(home_dir=tmp_path) is False


def test_macos_updater_stages_app_bundle_zip_and_rejects_windows_exe(tmp_path: Path, monkeypatch):
    assert is_newer_version("0.1.1", "0.1.0") is True
    data_dir = tmp_path / "appdata"
    monkeypatch.setattr(updater, "user_data_dir", lambda: data_dir)

    # Chặn zip-slip
    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../pwn.sh", "echo bad")
    with pytest.raises(ValueError):
        safe_extract_zip(bad_zip, tmp_path / "dest")

    # Tạo gói cập nhật chuẩn chứa AI Screen Helper.app/Contents/MacOS/AIScreenHelper
    feed_dir = tmp_path / "mac_updates"
    feed_dir.mkdir()
    pkg_zip = feed_dir / "AIScreenHelper-macOS-arm64.zip"
    with zipfile.ZipFile(pkg_zip, "w") as zf:
        zf.writestr("AI Screen Helper.app/Contents/MacOS/AIScreenHelper", "#!/bin/sh\necho ok\n")
        zf.writestr("AI Screen Helper.app/Contents/Resources/app_version.txt", "0.2.0\n")
    sha = hashlib.sha256(pkg_zip.read_bytes()).hexdigest()

    # Nếu trỏ nhầm vào gói .exe của Windows -> từ chối an toàn
    (feed_dir / "version.json").write_text(
        json.dumps({"version": "0.3.3", "package": "AIScreenHelper-Setup.exe"}),
        encoding="utf-8",
    )
    cfg = Config(raw=deep_merge(DEFAULTS, {"update": {"feed_url": str(feed_dir)}}))
    info_win, msg_win = fetch_update_info(cfg, cache_dir=tmp_path / "cache", current_version="0.1.0")
    assert info_win is None
    assert ".exe" in msg_win

    # Trỏ đúng gói .zip của macOS
    (feed_dir / "version.json").write_text(
        json.dumps({"version": "0.2.0", "package": "AIScreenHelper-macOS-arm64.zip", "sha256": sha}),
        encoding="utf-8",
    )
    info, _ = fetch_update_info(cfg, cache_dir=tmp_path / "cache", current_version="0.1.0")
    assert info is not None and info.version == "0.2.0"

    staged = stage_update(info, cfg)
    assert staged.ready is True
    assert staged.staged_path is not None and staged.staged_path.name == "AI Screen Helper.app"

    script = build_macos_update_script(
        staged_app=staged.staged_path,
        dest_app=Path("/Users/thanh/Applications/AI Screen Helper.app"),
        wait_pid=9876,
        overwrite_config=False,
        user_cfg_file=data_dir / "config.yaml",
    )
    assert "WAIT_PID=9876" in script
    assert "/usr/bin/ditto" in script
    assert "com.apple.quarantine" in script
    assert "sudo" not in script

    assert cleanup_applied_updates("0.2.0") == "0.2.0"


def test_macos_updater_http_basic_auth_header(tmp_path: Path, monkeypatch):
    import base64
    import httpx

    data_dir = tmp_path / "appdata_auth"
    monkeypatch.setattr(updater, "user_data_dir", lambda: data_dir)

    buf = tmp_path / "src.zip"
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("AI Screen Helper.app/Contents/MacOS/AIScreenHelper", "#!/bin/sh\necho ok\n")
    zip_bytes = buf.read_bytes()
    sha = hashlib.sha256(zip_bytes).hexdigest()

    expected_hdr = "Basic " + base64.b64encode(b"akw:AKSG@2017").decode("ascii")
    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        auth_val = request.headers.get("authorization", "")
        seen_auth.append(auth_val)
        if auth_val != expected_hdr:
            return httpx.Response(401, text="Unauthorized")
        if request.url.path.endswith("/version.json"):
            return httpx.Response(
                200,
                json={"version": "0.2.5", "package": "AIScreenHelper-macOS-arm64.zip", "sha256": sha},
            )
        return httpx.Response(200, content=zip_bytes, headers={"content-length": str(len(zip_bytes))})

    orig_client = updater.httpx.Client
    monkeypatch.setattr(
        updater.httpx,
        "Client",
        lambda *a, **kw: orig_client(*a, transport=httpx.MockTransport(handler), **kw),
    )

    cfg_no_auth = Config(raw=deep_merge(DEFAULTS, {"update": {"feed_url": "https://updatemac.doclang.io.vn/"}}))
    info_bad, msg_bad = fetch_update_info(cfg_no_auth, cache_dir=tmp_path / "c1", current_version="0.1.0")
    assert info_bad is None
    assert "401" in msg_bad

    cfg_auth = Config(
        raw=deep_merge(
            DEFAULTS,
            {"update": {"feed_url": "https://updatemac.doclang.io.vn/", "username": "akw", "password": "AKSG@2017"}},
        )
    )
    info_ok, _ = fetch_update_info(cfg_auth, cache_dir=tmp_path / "c2", current_version="0.1.0")
    assert info_ok is not None and info_ok.version == "0.2.5"
    staged = stage_update(info_ok, cfg_auth)
    assert staged.ready is True
    assert all(h == expected_hdr for h in seen_auth[1:])
