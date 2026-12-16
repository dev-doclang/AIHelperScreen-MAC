from __future__ import annotations

import io
import time

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
import pytest

from screenhelper.brain.suggestions import SuggestionItem
from screenhelper.capture.screen import encode_image_bytes
from screenhelper.config import APP_VERSION, load_config
from screenhelper.ui.about_dialog import AUTHOR_EMAIL, AUTHOR_NAME, AboutDialog
from screenhelper.ui.bubble import FloatingBubble
from screenhelper.ui.highlight_overlay import HighlightOverlay
from screenhelper.ui.icons import make_app_icon, make_menubar_icon
from screenhelper.ui.panel import DEFAULT_IMAGE_PROMPT, MAX_ATTACHMENTS, AssistantPanel, TicketDialog
from screenhelper.ui.permissions_dialog import PermissionsDialog
from screenhelper.ui.settings_dialog import SettingsDialog, SettingsPasswordDialog, verify_settings_password
from screenhelper.ui.tray import TrayController


def test_macos_hud_bubble_panel_permissions_and_stream_reset(qtbot):
    bubble = FloatingBubble(size=46, hotkey_spec="cmd+shift+space")
    qtbot.addWidget(bubble)
    assert "⌘⇧Space" in bubble.toolTip()
    bubble.set_error_alert(True)
    bubble.set_busy(True)
    bubble.set_busy(False)

    panel = AssistantPanel()
    qtbot.addWidget(panel)
    panel.prewarm()

    t0 = time.perf_counter()
    panel.open_near_bubble(bubble.geometry())
    panel.show_home("Finder · Kết nối tới máy chủ", is_error=True)
    panel.set_suggestions(
        [
            SuggestionItem("Kiểm tra kết nối SMB filesrv01", "p1"),
            SuggestionItem("Kiểm tra phân quyền thư mục", "p2"),
            SuggestionItem("Kiểm tra sức khỏe MacBook", "p3"),
        ]
    )
    open_ms = (time.perf_counter() - t0) * 1000.0
    assert open_ms < 60.0
    assert panel.is_showing_home()
    assert panel.suggest_box.count() == 3

    # Banner nhắc cấp quyền TCC trên macOS
    panel.set_permission_warning(missing_screen=True, missing_ax=False)
    assert not panel.perm_banner.isHidden()
    panel.set_permission_warning(missing_screen=False, missing_ax=False)
    assert panel.perm_banner.isHidden()

    # Stream + xóa câu đoán sớm khi bước vào vòng gọi tool
    panel.begin_turn("Đang đọc ngữ cảnh màn hình...")
    panel.append_token("Câu đoán sớm trước khi có dữ liệu tool...")
    panel._flush_stream()
    assert panel.stack.currentWidget() is panel.viewer

    panel.reset_stream_for_tool("Đang đọc DiagnosticReports...")
    assert panel.stack.currentWidget() is panel.skeleton

    full = (
        "### Nguyên nhân\nMáy in HP_KeToan đang ở trạng thái Paused.\n"
        "```screenhelper-meta\n"
        '{"needs_it": true, "highlight": {"label": "Resume", "bbox": [100, 200, 300, 260]}, '
        '"steps": [{"title": "Mở Máy in & Máy quét", "detail": "Bấm Resume trong Print Center", '
        '"open": "x-apple.systempreferences:com.apple.Print-Scan-Settings.extension", "bbox": [100, 200, 300, 260]}]}'
        "\n```"
    )
    meta = panel.finish_turn(full)
    assert meta.needs_it is True
    assert len(meta.steps) == 1
    assert not panel.step_card.isHidden()

    overlay = HighlightOverlay()
    qtbot.addWidget(overlay)
    overlay.show_physical_rect((100, 100, 260, 180), label="Resume", seconds=2)
    overlay.clear()


def test_dialogs_password_about_permissions_and_ram_attachments(qtbot):
    assert verify_settings_password("AKSG@2017") is True
    assert verify_settings_password("wrong") is False

    pw_dlg = SettingsPasswordDialog()
    qtbot.addWidget(pw_dlg)
    pw_dlg.pw_edit.setText("AKSG@2017")
    pw_dlg._check()
    assert pw_dlg.result() == SettingsPasswordDialog.DialogCode.Accepted

    sdlg = SettingsDialog(load_config())
    qtbot.addWidget(sdlg)
    assert bool(sdlg.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)

    tdlg = TicketDialog("Ticket Mac")
    qtbot.addWidget(tdlg)
    assert tdlg.parent() is None

    pdlg = PermissionsDialog()
    qtbot.addWidget(pdlg)
    st = pdlg.refresh_status()
    assert st.all_granted is True

    adlg = AboutDialog()
    qtbot.addWidget(adlg)
    summary = adlg.summary_text()
    assert AUTHOR_NAME == "Độc Lang"
    assert AUTHOR_EMAIL == "dev.doclang@gmail.com"
    assert "Phòng CNTT" in summary
    assert APP_VERSION in summary
    assert "macOS" in summary

    mb_icon = make_menubar_icon(18)
    assert mb_icon.isMask() is True

    tray = TrayController(make_app_icon(32), allow_local_settings=False)
    actions = {a.text(): a for a in tray.tray.contextMenu().actions() if a.text()}
    assert "Giới thiệu..." in actions and actions["Giới thiệu..."].isVisible()
    assert "Quyền truy cập macOS..." in actions and actions["Quyền truy cập macOS..."].isVisible()
    assert "Cấu hình kết nối AI..." in actions and not actions["Cấu hình kết nối AI..."].isVisible()

    # Kiểm tra mã hóa & dán ảnh trên RAM
    big = Image.new("RGBA", (2000, 1000), (10, 50, 180, 200))
    buf = io.BytesIO()
    big.save(buf, format="PNG")
    png_bytes = buf.getvalue()
    url, sz = encode_image_bytes(png_bytes, max_side=1600)
    assert url.startswith("data:image/jpeg;base64,")
    assert max(sz) == 1600
    with pytest.raises(ValueError):
        encode_image_bytes(b"corrupt")

    panel = AssistantPanel()
    qtbot.addWidget(panel)
    sent: list[tuple[str, list]] = []
    panel.ask_with_images_submitted.connect(lambda txt, imgs: sent.append((txt, imgs)))

    for i in range(MAX_ATTACHMENTS + 1):
        panel.attach_image_bytes(f"img_{i}.png", png_bytes)
    assert panel.attachment_count() == MAX_ATTACHMENTS

    panel.remove_attachment(0)
    qimg = QImage(32, 32, QImage.Format.Format_ARGB32)
    qimg.fill(0xFF2288EE)
    QApplication.clipboard().setImage(qimg)
    assert panel.ask_input._try_paste_image() is True
    assert panel.attachment_count() == MAX_ATTACHMENTS

    panel._submit_input()
    assert len(sent) == 1 and sent[0][0] == DEFAULT_IMAGE_PROMPT
    assert panel.attachment_count() == 0


def test_controller_wires_all_signals_cleanly(qtbot):
    from screenhelper.app import ScreenHelperController

    qapp = QApplication.instance()
    ctrl = ScreenHelperController(qapp, force_admin_config=False)
    try:
        assert ctrl.bubble is not None
        assert ctrl.panel is not None
        assert ctrl.tray is not None
        assert "⌘⇧Space" in ctrl.bubble.toolTip()
    finally:
        ctrl.quit()

