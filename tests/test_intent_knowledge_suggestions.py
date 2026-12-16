from __future__ import annotations

from pathlib import Path

from screenhelper.brain.intent import ItTopic, Mode, detect_intent
from screenhelper.brain.knowledge import KnowledgeBase
from screenhelper.brain.suggestions import build_local_suggestions, parse_ai_suggestions
from screenhelper.capture.ax import ERROR_THRESHOLD, WindowInfo, score_error
from screenhelper.capture.snapshot import Snapshot
from screenhelper.ui.hotkey import CMD_KEY, SHIFT_KEY, format_hotkey_display, parse_hotkey


def test_macos_error_scoring_and_intent_detection():
    dlg = WindowInfo(
        hwnd=101,
        title="Finder",
        class_name="AXWindow:AXSheet",
        process_name="Finder",
        rect=(200, 200, 620, 380),
        texts=["There was a problem connecting to the server “filesrv01”.", "Check the server name or IP address."],
        is_dialog=True,
    )
    dlg.error_score = score_error(dlg)
    assert dlg.error_score >= ERROR_THRESHOLD

    snap = Snapshot(window=dlg, error_dialogs=[dlg])
    intent = detect_intent(snap, "")
    assert intent.mode == Mode.EXPLAIN_ERROR
    assert intent.topic == ItTopic.NETWORK


def test_vietnamese_bm25_knowledge_base_accent_insensitive(tmp_path: Path):
    kb_dir = tmp_path / "knowledge"
    kb_dir.mkdir()
    (kb_dir / "may_in_mac.md").write_text(
        "# Máy in tầng 3\nTrên MacBook hãy thêm máy in IPP tại địa chỉ 192.168.10.203 (AirPrint).",
        encoding="utf-8",
    )
    kb = KnowledgeBase(dirs=[kb_dir])
    hits = kb.search("cach them may in tang 3 tren macbook")
    assert len(hits) == 1
    assert "192.168.10.203" in hits[0].content


def test_local_and_ai_suggestions_and_macos_hotkey_parser():
    w = WindowInfo(
        hwnd=55,
        title="Connect",
        class_name="AXWindow:AXDialog",
        process_name="Finder",
        rect=(100, 100, 500, 300),
        texts=["Cannot connect to smb://filesrv01/ketoan"],
    )
    snap = Snapshot(window=w)
    items = build_local_suggestions(snap, limit=3)
    assert len(items) == 3
    assert any("filesrv01" in it.label for it in items)

    ai_items = parse_ai_suggestions(
        '```json\n[{"label":"Kiểm tra cổng SMB 445","prompt":"Kiểm tra cổng 445"},{"label":"Kiểm tra lỗi nhanh","prompt":"x"}]\n```'
    )
    assert len(ai_items) == 1
    assert ai_items[0].label == "Kiểm tra cổng SMB 445"

    parsed = parse_hotkey("cmd+shift+space")
    assert parsed is not None
    mods, keycode = parsed
    assert (mods & CMD_KEY) and (mods & SHIFT_KEY)
    assert keycode == 0x31
    assert format_hotkey_display("cmd+shift+space") == "⌘⇧Space"
