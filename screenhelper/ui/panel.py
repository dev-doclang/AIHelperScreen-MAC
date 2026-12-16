"""Panel HUD tối giản trên macOS (Obsidian / Zinc monochrome, không emoji, chuyển động 60 FPS).

Các trang trong QStackedWidget:
- Home (`home_view`): hiện ngay khi bấm nút nổi / ⌘⇧Space — nút ĐỎ **Kiểm tra lỗi nhanh** + 3 gợi ý theo cửa sổ.
- Skeleton (`skeleton`): hiệu ứng tải 60 FPS khi chờ token đầu hoặc đang chạy tool chẩn đoán.
- Viewer (`viewer`): hiển thị phản hồi Markdown streaming kèm thanh hướng dẫn từng bước (`step_card`).
"""
from __future__ import annotations

import math
from pathlib import Path
import sys

from PySide6.QtCore import (
    QBuffer,
    QEasingCurve,
    QIODevice,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QKeySequence, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..brain.prompts import AssistantMeta, GuidedStep, split_response_meta
from ..brain.suggestions import QUICK_ERROR_LABEL, SuggestionItem
from ..capture.clipboard import write_clipboard_text
from ..capture.macutil import configure_hud_window
from ..tools.settings_catalog import normalize_settings_target
from .icons import icon_glyph
from .motion import DUR_CLOSE_MS, DUR_OPEN_MS, FRAME_60FPS_MS, animations_enabled

PANEL_QSS = """
QWidget {
    font-family: ".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue", "Segoe UI";
}
QFrame#hudCard {
    background-color: #111114;
    border: 1px solid #27272F;
    border-radius: 12px;
}
QFrame#hairline {
    background-color: #202027;
    border: none;
    max-height: 1px;
    min-height: 1px;
}
QLabel#ctxLbl {
    color: #A1A1AA;
    font-size: 12px;
    font-weight: 500;
    background: transparent;
}
QFrame#ctxBanner {
    background-color: #171B24;
    border: none;
    border-bottom: 1px solid #253046;
}
QLabel#ctxBannerLbl {
    color: #BFDBFE;
    font-size: 11.5px;
    font-weight: 500;
}
QFrame#permBanner {
    background-color: #231A0F;
    border: none;
    border-bottom: 1px solid #4A3316;
}
QLabel#permBannerLbl {
    color: #FDE68A;
    font-size: 11.5px;
    font-weight: 500;
    background: transparent;
}
QPushButton#permBtn {
    background-color: #F59E0B;
    color: #1C1204;
    border: none;
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 700;
}
QPushButton#permBtn:hover {
    background-color: #FBBF24;
}
QFrame#updateBanner {
    background-color: #112019;
    border: none;
    border-bottom: 1px solid #1E4634;
}
QLabel#updateBannerLbl {
    color: #A7F3D0;
    font-size: 11.5px;
    font-weight: 600;
    background: transparent;
}
QPushButton#updateBtn {
    background-color: #10B981;
    color: #052E16;
    border: none;
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 700;
}
QPushButton#updateBtn:hover {
    background-color: #34D399;
}
QPushButton#updateBtn:disabled {
    background-color: #1B3B2D;
    color: #6EE7B7;
}
QLabel#homeCaption {
    color: #71717A;
    font-size: 11px;
    font-weight: 600;
    background: transparent;
}
QLabel#suggestHint {
    color: #71717A;
    font-size: 11px;
    background: transparent;
}
QPushButton#quickErrorBtn {
    background-color: #DC2626;
    color: #FFFFFF;
    border: 1px solid #EF4444;
    border-radius: 9px;
    padding: 10px 14px;
    font-size: 13px;
    font-weight: 700;
    text-align: left;
}
QPushButton#quickErrorBtn:hover {
    background-color: #EF4444;
    border-color: #F87171;
}
QPushButton#quickErrorBtn:pressed {
    background-color: #B91C1C;
    padding-top: 11px;
    padding-bottom: 9px;
}
QPushButton#quickErrorMiniBtn {
    background-color: #DC2626;
    color: #FFFFFF;
    border: 1px solid #EF4444;
    border-radius: 7px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 700;
}
QPushButton#quickErrorMiniBtn:hover {
    background-color: #EF4444;
}
QPushButton#quickErrorMiniBtn:pressed {
    background-color: #B91C1C;
}
QPushButton#suggestBtn {
    background-color: #18181E;
    color: #E4E4E7;
    border: 1px solid #27272F;
    border-radius: 8px;
    padding: 10px 12px;
    font-size: 12.5px;
    font-weight: 500;
    text-align: left;
}
QPushButton#suggestBtn:hover {
    background-color: #21212A;
    border-color: #383846;
    color: #FFFFFF;
}
QPushButton#suggestBtn:pressed {
    background-color: #15151B;
    padding-top: 11px;
    padding-bottom: 9px;
}
QPushButton#linkBtn {
    background: transparent;
    border: none;
    color: #71717A;
    font-size: 11px;
    font-weight: 500;
    padding: 2px 4px;
}
QPushButton#linkBtn:hover {
    color: #E4E4E7;
}
QTextBrowser#viewer {
    background-color: transparent;
    border: none;
    padding: 4px 2px;
    color: #E4E4E7;
    font-size: 13px;
    selection-background-color: #2563EB;
}
QFrame#stepStrip {
    background-color: #15151A;
    border: none;
    border-top: 1px solid #23232B;
}
QLabel#stepIndex {
    color: #71717A;
    font-family: "SF Mono", "Menlo", "Cascadia Mono", "Consolas";
    font-size: 10px;
    font-weight: 600;
}
QLabel#stepTitle {
    color: #F4F4F5;
    font-size: 12.5px;
    font-weight: 600;
}
QLabel#stepDetail {
    color: #A1A1AA;
    font-size: 12px;
}
QPushButton#iconBtn {
    background-color: transparent;
    border: none;
    border-radius: 6px;
    padding: 4px;
}
QPushButton#iconBtn:hover {
    background-color: #22222A;
}
QPushButton#iconBtn:pressed {
    background-color: #19191F;
    padding-top: 5px;
    padding-bottom: 3px;
}
QPushButton#ghostBtn {
    background-color: #1A1A20;
    color: #D4D4D8;
    border: 1px solid #27272F;
    border-radius: 7px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 500;
}
QPushButton#ghostBtn:hover {
    background-color: #23232B;
    color: #FAFAFA;
    border-color: #363642;
}
QPushButton#ghostBtn:pressed {
    background-color: #16161B;
    padding-top: 5px;
    padding-bottom: 3px;
}
QPushButton#primaryBtn {
    background-color: #F4F4F5;
    color: #09090B;
    border: none;
    border-radius: 7px;
    padding: 5px 11px;
    font-size: 11.5px;
    font-weight: 600;
}
QPushButton#primaryBtn:hover {
    background-color: #FFFFFF;
}
QPushButton#primaryBtn:pressed {
    background-color: #D4D4D8;
    padding-top: 6px;
    padding-bottom: 4px;
}
QPushButton#itBtnAlert {
    background-color: #221A11;
    color: #FBBF24;
    border: 1px solid #B45309;
    border-radius: 7px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 600;
}
QPushButton#itBtnAlert:hover {
    background-color: #2C2114;
    border-color: #D97706;
}
QFrame#composerBox {
    background-color: #18181E;
    border: 1px solid #282832;
    border-radius: 8px;
}
QFrame#composerBox[dragOver="true"] {
    border: 1px solid #3B82F6;
    background-color: #171D2B;
}
QFrame#hudCard[dragOver="true"] {
    border: 1px solid #3B82F6;
}
QLabel#attachHint {
    color: #8A8A96;
    font-size: 11px;
    background: transparent;
}
QPushButton#thumbRemoveBtn {
    background-color: #09090B;
    color: #F4F4F5;
    border: 1px solid #3F3F46;
    border-radius: 8px;
    padding: 0px;
    font-size: 10px;
    font-weight: 700;
}
QPushButton#thumbRemoveBtn:hover {
    background-color: #DC2626;
    border-color: #EF4444;
    color: #FFFFFF;
}
QLineEdit#askInput {
    background: transparent;
    border: none;
    padding: 5px 6px;
    font-size: 12.5px;
    color: #F4F4F5;
}
QPushButton#sendBtn {
    background-color: #F4F4F5;
    border: none;
    border-radius: 6px;
}
QPushButton#sendBtn:hover {
    background-color: #FFFFFF;
}
QPushButton#stopBtn {
    background-color: #272730;
    border: 1px solid #3F3F46;
    border-radius: 6px;
}
"""

DOC_CSS = """
body { color: #D4D4D8; font-family: '.AppleSystemUIFont', 'SF Pro Text', 'Helvetica Neue', 'Segoe UI'; font-size: 13px; line-height: 1.52; }
h1, h2, h3 { color: #FAFAFA; font-size: 13.5px; font-weight: 600; margin-top: 10px; margin-bottom: 4px; }
p { margin-top: 4px; margin-bottom: 6px; }
ul, ol { margin-top: 4px; margin-bottom: 8px; margin-left: 18px; }
li { margin-bottom: 4px; }
code { background-color: #1E1E26; color: #F4F4F5; font-family: 'SF Mono', 'Menlo', 'Consolas'; font-size: 12px; padding: 1px 4px; }
pre { background-color: #18181F; color: #E4E4E7; padding: 8px; margin: 6px 0; }
strong { color: #FAFAFA; }
"""

DIALOG_DARK_QSS = """
QDialog {
    background-color: #111114;
    color: #F4F4F5;
    font-family: ".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue", "Segoe UI";
}
QLabel { color: #D4D4D8; font-size: 12.5px; }
QPlainTextEdit {
    background-color: #18181E;
    color: #E4E4E7;
    border: 1px solid #27272F;
    border-radius: 8px;
    padding: 8px;
}
QPushButton {
    background-color: #1E1E25;
    color: #E4E4E7;
    border: 1px solid #2E2E38;
    border-radius: 7px;
    padding: 6px 14px;
    font-size: 12px;
}
QPushButton:hover { background-color: #272730; }
QPushButton#primaryBtn {
    background-color: #F4F4F5;
    color: #09090B;
    border: none;
    font-weight: 600;
}
"""


class StatusDot(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self._mode = "idle"
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_60FPS_MS)
        self._timer.timeout.connect(self._tick)

    def set_mode(self, mode: str) -> None:
        if self._mode == mode:
            return
        self._mode = mode
        if mode == "busy" and animations_enabled():
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.12) % (math.tau * 10)
        self.update()

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        if self._mode == "error":
            col = QColor("#EF4444")
        elif self._mode == "busy":
            alpha = int(125 + 130 * (0.5 + 0.5 * math.sin(self._phase)))
            col = QColor(59, 130, 246, alpha)
        else:
            col = QColor("#52525B")
        p.setBrush(col)
        p.drawEllipse(QRectF(1.5, 1.5, 7.0, 7.0))


class SkeletonView(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._status = "Đang đọc ngữ cảnh màn hình..."
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_60FPS_MS)
        self._timer.timeout.connect(self._tick)

    def start(self, status: str) -> None:
        self._status = status
        if animations_enabled():
            self._timer.start()
        self.update()

    def set_status(self, status: str) -> None:
        self._status = status
        self.update()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.08) % (math.tau * 10)
        self.update()

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())

        p.setPen(QColor("#71717A"))
        p.setFont(QFont(".AppleSystemUIFont" if sys.platform == "darwin" else "Segoe UI", 10))
        p.drawText(QRectF(4, 8, w - 8, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._status)

        widths = [0.46, 0.92, 0.84, 0.63]
        heights = [13.0, 10.0, 10.0, 10.0]
        y = 40.0
        p.setPen(Qt.PenStyle.NoPen)
        for idx, (wf, h) in enumerate(zip(widths, heights)):
            wave = 0.5 + 0.5 * math.sin(self._phase - idx * 0.55)
            v = int(26 + 13 * wave)
            p.setBrush(QColor(v, v, v + 6))
            p.drawRoundedRect(QRectF(4.0, y, max(40.0, (w - 12.0) * wf), h), 4.0, 4.0)
            y += h + (14.0 if idx == 0 else 10.0)


class TicketDialog(QDialog):
    def __init__(self, ticket_text: str, anchor_rect: QRect | None = None) -> None:
        super().__init__(
            None,
            Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowCloseButtonHint,
        )
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowTitle("Phiếu thông tin chuyển bộ phận IT")
        self.resize(540, 430)
        self.setStyleSheet(DIALOG_DARK_QSS)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hint = QLabel("Thông tin máy Mac và mã lỗi gốc đã được sao chép vào Clipboard để bạn dán (⌘+V) gửi bộ phận IT:")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.box = QPlainTextEdit(ticket_text)
        self.box.setReadOnly(True)
        self.box.setFont(QFont("Menlo" if sys.platform == "darwin" else "Consolas", 10))
        lay.addWidget(self.box, 1)

        row = QHBoxLayout()
        self.lbl_copied = QLabel("Đã sao chép vào Clipboard")
        self.lbl_copied.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 600;")
        row.addWidget(self.lbl_copied)
        row.addStretch(1)

        btn_copy = QPushButton("Sao chép lại")
        btn_copy.clicked.connect(self._copy_again)
        row.addWidget(btn_copy)

        btn_close = QPushButton("Đóng")
        btn_close.setObjectName("primaryBtn")
        btn_close.setDefault(True)
        btn_close.clicked.connect(self.accept)
        row.addWidget(btn_close)
        lay.addLayout(row)

        scr = (
            (QGuiApplication.screenAt(anchor_rect.center()) or QGuiApplication.primaryScreen())
            if anchor_rect is not None
            else QGuiApplication.primaryScreen()
        )
        if scr:
            avail = scr.availableGeometry()
            self.move(avail.center().x() - self.width() // 2, avail.center().y() - self.height() // 2)

    def _copy_again(self) -> None:
        if write_clipboard_text(self.box.toPlainText()):
            self.lbl_copied.setText("Đã sao chép lại vào Clipboard")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.raise_()
        self.activateWindow()


MAX_ATTACHMENTS = 4
MAX_IMAGE_FILE_BYTES = 15 * 1024 * 1024
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif"}
DEFAULT_IMAGE_PROMPT = "Hãy đọc và phân tích ảnh đính kèm này."


def _qimage_to_png_bytes(qimg: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    qimg.save(buf, "PNG")
    data = bytes(buf.data())
    buf.close()
    return data


def _make_rounded_thumb(raw_bytes: bytes, size: int = 44) -> QPixmap | None:
    qimg = QImage.fromData(raw_bytes)
    if qimg.isNull():
        return None
    scaled = qimg.scaled(
        size * 2,
        size * 2,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - size * 2) // 2)
    y = max(0, (scaled.height() - size * 2) // 2)
    cropped = scaled.copy(x, y, size * 2, size * 2)
    out = QPixmap(size * 2, size * 2)
    out.setDevicePixelRatio(2.0)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0.5, 0.5, size - 1.0, size - 1.0), 6.0, 6.0)
    p.setClipPath(clip)
    p.drawImage(QRectF(0, 0, size, size), cropped)
    p.setClipping(False)
    p.setPen(QColor("#32323E"))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1.0, size - 1.0), 6.0, 6.0)
    p.end()
    return out


class ComposerLineEdit(QLineEdit):
    """Ô nhập hỗ trợ dán ảnh trực tiếp trên RAM bằng ⌘V / Ctrl+V (ảnh chụp màn hình ⌘⌃⇧4 hoặc tệp ảnh)."""

    image_pasted = Signal(str, bytes)
    image_file_pasted = Signal(str)

    def _try_paste_image(self) -> bool:
        cb = QApplication.clipboard()
        if cb is None:
            return False
        md = cb.mimeData()
        if md is None:
            return False
        if md.hasImage():
            qimg = cb.image()
            if not qimg.isNull():
                data = _qimage_to_png_bytes(qimg)
                if data:
                    self.image_pasted.emit("Ảnh dán", data)
                    return True
        if md.hasUrls():
            handled = False
            for url in md.urls():
                if url.isLocalFile():
                    local = url.toLocalFile()
                    if Path(local).suffix.lower() in ALLOWED_IMAGE_EXTS:
                        self.image_file_pasted.emit(local)
                        handled = True
            if handled:
                return True
        return False

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.matches(QKeySequence.StandardKey.Paste) and self._try_paste_image():
            event.accept()
            return
        super().keyPressEvent(event)

    def paste(self) -> None:
        if not self._try_paste_image():
            super().paste()


def _hairline() -> QFrame:
    line = QFrame()
    line.setObjectName("hairline")
    return line


class AssistantPanel(QWidget):
    ask_submitted = Signal(str, bool)
    ask_with_images_submitted = Signal(str, list)
    quick_error_requested = Signal()
    suggestion_clicked = Signal(str)
    refresh_suggestions_requested = Signal()
    show_home_requested = Signal()
    recapture_requested = Signal()
    cancel_requested = Signal()
    open_uri_requested = Signal(str)
    highlight_requested = Signal(object, str)
    step_verify_requested = Signal(int, str)
    ticket_requested = Signal()
    new_session_requested = Signal()
    update_requested = Signal()
    dismiss_update_requested = Signal()
    permissions_requested = Signal()

    def __init__(self, width: int = 416, height: int = 548) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)
        self.resize(width + 20, height + 20)
        self.setStyleSheet(PANEL_QSS)

        self.capture_excluded = False
        self._raw_stream = ""
        self._has_first_token = False
        self._dirty = False
        self._busy = False
        self._is_error_ctx = False
        self._meta = AssistantMeta()
        self._steps: list[GuidedStep] = []
        self._step_idx = 0
        self._drag_offset: QPoint | None = None
        self._shadow_cache: QPixmap | None = None
        self._suggestions: list[SuggestionItem] = []
        self._attachments: list[tuple[str, bytes, QPixmap]] = []
        self._paste_seq = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 12)

        self.card = QFrame()
        self.card.setObjectName("hudCard")

        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(0, 0, 0, 0)
        card_lay.setSpacing(0)

        # 1. Thanh tiêu đề mỏng 40px
        hdr_wrap = QWidget()
        hdr_wrap.setFixedHeight(40)
        hdr = QHBoxLayout(hdr_wrap)
        hdr.setContentsMargins(14, 0, 10, 0)
        hdr.setSpacing(8)

        self.status_dot = StatusDot()
        hdr.addWidget(self.status_dot)

        self.ctx_lbl = QLabel("Sẵn sàng đọc màn hình")
        self.ctx_lbl.setObjectName("ctxLbl")
        hdr.addWidget(self.ctx_lbl, 1)

        self.btn_resnap = QPushButton()
        self.btn_resnap.setObjectName("iconBtn")
        self.btn_resnap.setFixedSize(26, 26)
        self.btn_resnap.setIcon(icon_glyph("scan", "#A1A1AA", 15))
        self.btn_resnap.setIconSize(QSize(15, 15))
        self.btn_resnap.setToolTip("Xem gợi ý cho màn hình hiện tại")
        self.btn_resnap.clicked.connect(self.show_home_requested.emit)
        hdr.addWidget(self.btn_resnap)

        btn_new = QPushButton()
        btn_new.setObjectName("iconBtn")
        btn_new.setFixedSize(26, 26)
        btn_new.setIcon(icon_glyph("refresh", "#A1A1AA", 15))
        btn_new.setIconSize(QSize(15, 15))
        btn_new.setToolTip("Làm mới phiên hội thoại")
        btn_new.clicked.connect(self.new_session_requested.emit)
        hdr.addWidget(btn_new)

        btn_close = QPushButton()
        btn_close.setObjectName("iconBtn")
        btn_close.setFixedSize(26, 26)
        btn_close.setIcon(icon_glyph("close", "#A1A1AA", 15))
        btn_close.setIconSize(QSize(15, 15))
        btn_close.setToolTip("Đóng (Esc)")
        btn_close.clicked.connect(self.close_animated)
        hdr.addWidget(btn_close)

        card_lay.addWidget(hdr_wrap)
        card_lay.addWidget(_hairline())

        # 1a. Dải cảnh báo thiếu quyền TCC trên macOS (chỉ hiện khi chưa cấp Screen Recording / Accessibility)
        self.perm_banner = QFrame()
        self.perm_banner.setObjectName("permBanner")
        pb_lay = QHBoxLayout(self.perm_banner)
        pb_lay.setContentsMargins(14, 7, 10, 7)
        pb_lay.setSpacing(6)

        self.perm_banner_lbl = QLabel("Cần cấp quyền Ghi màn hình / Trợ năng")
        self.perm_banner_lbl.setObjectName("permBannerLbl")
        pb_lay.addWidget(self.perm_banner_lbl, 1)

        self.btn_open_perms = QPushButton("Cấp quyền")
        self.btn_open_perms.setObjectName("permBtn")
        self.btn_open_perms.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_perms.clicked.connect(self.permissions_requested.emit)
        pb_lay.addWidget(self.btn_open_perms)

        self.perm_banner.hide()
        card_lay.addWidget(self.perm_banner)

        # 1b. Dải thông báo cập nhật phiên bản mới
        self.update_banner = QFrame()
        self.update_banner.setObjectName("updateBanner")
        ub_lay = QHBoxLayout(self.update_banner)
        ub_lay.setContentsMargins(14, 7, 8, 7)
        ub_lay.setSpacing(6)

        self.update_banner_lbl = QLabel("")
        self.update_banner_lbl.setObjectName("updateBannerLbl")
        ub_lay.addWidget(self.update_banner_lbl, 1)

        self.btn_update_now = QPushButton("Cập nhật ngay")
        self.btn_update_now.setObjectName("updateBtn")
        self.btn_update_now.setIcon(icon_glyph("download", "#052E16", 13))
        self.btn_update_now.setIconSize(QSize(13, 13))
        self.btn_update_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update_now.clicked.connect(self.update_requested.emit)
        ub_lay.addWidget(self.btn_update_now)

        btn_ub_close = QPushButton()
        btn_ub_close.setObjectName("iconBtn")
        btn_ub_close.setFixedSize(22, 22)
        btn_ub_close.setIcon(icon_glyph("close", "#6EE7B7", 12))
        btn_ub_close.setIconSize(QSize(12, 12))
        btn_ub_close.setToolTip("Ẩn thông báo tạm thời")
        btn_ub_close.clicked.connect(self._on_dismiss_update)
        ub_lay.addWidget(btn_ub_close)

        self.update_banner.hide()
        card_lay.addWidget(self.update_banner)

        # 1c. Dải báo chuyển cửa sổ mới
        self.ctx_banner = QFrame()
        self.ctx_banner.setObjectName("ctxBanner")
        bn_lay = QHBoxLayout(self.ctx_banner)
        bn_lay.setContentsMargins(14, 7, 10, 7)
        bn_lay.setSpacing(6)

        self.ctx_banner_lbl = QLabel("")
        self.ctx_banner_lbl.setObjectName("ctxBannerLbl")
        bn_lay.addWidget(self.ctx_banner_lbl, 1)

        btn_bn_home = QPushButton("Xem gợi ý")
        btn_bn_home.setObjectName("ghostBtn")
        btn_bn_home.clicked.connect(self.show_home_requested.emit)
        bn_lay.addWidget(btn_bn_home)

        self.ctx_banner.hide()
        card_lay.addWidget(self.ctx_banner)

        # 2. Vùng nội dung chính
        body_wrap = QWidget()
        body_lay = QVBoxLayout(body_wrap)
        body_lay.setContentsMargins(14, 12, 14, 10)
        body_lay.setSpacing(0)

        self.stack = QStackedWidget()

        self.home_view = QWidget()
        hv_lay = QVBoxLayout(self.home_view)
        hv_lay.setContentsMargins(0, 2, 0, 0)
        hv_lay.setSpacing(10)

        self.home_headline = QLabel("Màn hình hiện tại")
        self.home_headline.setStyleSheet("color: #F4F4F5; font-size: 14px; font-weight: 600; background: transparent;")
        self.home_headline.setWordWrap(True)
        hv_lay.addWidget(self.home_headline)

        self.home_sub_lbl = QLabel("Chọn thao tác nhanh hoặc gõ câu hỏi bên dưới.")
        self.home_sub_lbl.setStyleSheet("color: #8A8A96; font-size: 12px; background: transparent;")
        self.home_sub_lbl.setWordWrap(True)
        hv_lay.addWidget(self.home_sub_lbl)

        self.btn_quick_error = QPushButton(f"  {QUICK_ERROR_LABEL}")
        self.btn_quick_error.setObjectName("quickErrorBtn")
        self.btn_quick_error.setIcon(icon_glyph("alert", "#FFFFFF", 17))
        self.btn_quick_error.setIconSize(QSize(17, 17))
        self.btn_quick_error.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_quick_error.setToolTip("Đọc màn hình hiện tại và gửi ngay về server AI để kiểm tra lỗi")
        self.btn_quick_error.clicked.connect(self.quick_error_requested.emit)
        hv_lay.addWidget(self.btn_quick_error)

        s_hdr = QHBoxLayout()
        s_hdr.setContentsMargins(0, 6, 0, 0)
        lbl_s = QLabel("GỢI Ý THEO MÀN HÌNH")
        lbl_s.setObjectName("homeCaption")
        s_hdr.addWidget(lbl_s)
        s_hdr.addStretch(1)

        self.btn_refresh_suggest = QPushButton("Làm mới gợi ý")
        self.btn_refresh_suggest.setObjectName("linkBtn")
        self.btn_refresh_suggest.setIcon(icon_glyph("sparkle", "#8A8A96", 12))
        self.btn_refresh_suggest.setIconSize(QSize(12, 12))
        self.btn_refresh_suggest.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh_suggest.clicked.connect(self.refresh_suggestions_requested.emit)
        s_hdr.addWidget(self.btn_refresh_suggest)
        hv_lay.addLayout(s_hdr)

        self.suggest_box = QVBoxLayout()
        self.suggest_box.setContentsMargins(0, 0, 0, 0)
        self.suggest_box.setSpacing(7)
        hv_lay.addLayout(self.suggest_box)

        self.suggest_status_lbl = QLabel("")
        self.suggest_status_lbl.setObjectName("suggestHint")
        self.suggest_status_lbl.hide()
        hv_lay.addWidget(self.suggest_status_lbl)
        hv_lay.addStretch(1)

        self.skeleton = SkeletonView()

        self.viewer = QTextBrowser()
        self.viewer.setObjectName("viewer")
        self.viewer.setOpenExternalLinks(False)
        self.viewer.document().setDefaultStyleSheet(DOC_CSS)
        self.viewer.document().setDocumentMargin(2)

        self.stack.addWidget(self.home_view)
        self.stack.addWidget(self.skeleton)
        self.stack.addWidget(self.viewer)
        self.stack.setCurrentWidget(self.home_view)
        body_lay.addWidget(self.stack, 1)
        card_lay.addWidget(body_wrap, 1)

        # 3. Dải Guided Step
        self.step_card = QFrame()
        self.step_card.setObjectName("stepStrip")
        sc_lay = QVBoxLayout(self.step_card)
        sc_lay.setContentsMargins(14, 10, 14, 10)
        sc_lay.setSpacing(6)

        step_hdr = QHBoxLayout()
        step_hdr.setSpacing(8)
        self.step_idx_lbl = QLabel("BƯỚC 01/01")
        self.step_idx_lbl.setObjectName("stepIndex")
        step_hdr.addWidget(self.step_idx_lbl)

        self.step_title_lbl = QLabel("")
        self.step_title_lbl.setObjectName("stepTitle")
        self.step_title_lbl.setWordWrap(True)
        step_hdr.addWidget(self.step_title_lbl, 1)
        sc_lay.addLayout(step_hdr)

        self.step_detail_lbl = QLabel("")
        self.step_detail_lbl.setObjectName("stepDetail")
        self.step_detail_lbl.setWordWrap(True)
        sc_lay.addWidget(self.step_detail_lbl)

        sc_btns = QHBoxLayout()
        sc_btns.setSpacing(6)
        self.btn_open_setting = QPushButton("Mở cài đặt")
        self.btn_open_setting.setObjectName("ghostBtn")
        self.btn_open_setting.setIcon(icon_glyph("external", "#D4D4D8", 13))
        self.btn_open_setting.setIconSize(QSize(13, 13))
        self.btn_open_setting.clicked.connect(self._on_open_step_uri)
        sc_btns.addWidget(self.btn_open_setting)

        self.btn_point = QPushButton("Chỉ vị trí")
        self.btn_point.setObjectName("ghostBtn")
        self.btn_point.setIcon(icon_glyph("target", "#D4D4D8", 13))
        self.btn_point.setIconSize(QSize(13, 13))
        self.btn_point.clicked.connect(self._on_point_step)
        sc_btns.addWidget(self.btn_point)

        sc_btns.addStretch(1)
        self.btn_prev_step = QPushButton()
        self.btn_prev_step.setObjectName("ghostBtn")
        self.btn_prev_step.setFixedSize(28, 26)
        self.btn_prev_step.setIcon(icon_glyph("chevron_left", "#D4D4D8", 13))
        self.btn_prev_step.clicked.connect(lambda: self._move_step(-1))
        sc_btns.addWidget(self.btn_prev_step)

        self.btn_done_step = QPushButton("Hoàn tất bước")
        self.btn_done_step.setObjectName("primaryBtn")
        self.btn_done_step.setIcon(icon_glyph("check", "#09090B", 13))
        self.btn_done_step.setIconSize(QSize(13, 13))
        self.btn_done_step.clicked.connect(self._on_verify_step)
        sc_btns.addWidget(self.btn_done_step)
        sc_lay.addLayout(sc_btns)

        self.step_card.hide()
        card_lay.addWidget(self.step_card)

        # 4. Chân panel
        card_lay.addWidget(_hairline())
        footer = QWidget()
        ft_lay = QVBoxLayout(footer)
        ft_lay.setContentsMargins(12, 8, 12, 11)
        ft_lay.setSpacing(7)

        actions = QHBoxLayout()
        actions.setSpacing(6)

        self.btn_quick_error_mini = QPushButton(QUICK_ERROR_LABEL)
        self.btn_quick_error_mini.setObjectName("quickErrorMiniBtn")
        self.btn_quick_error_mini.setIcon(icon_glyph("alert", "#FFFFFF", 13))
        self.btn_quick_error_mini.setIconSize(QSize(13, 13))
        self.btn_quick_error_mini.clicked.connect(self.quick_error_requested.emit)
        self.btn_quick_error_mini.hide()
        actions.addWidget(self.btn_quick_error_mini)

        self.btn_highlight_main = QPushButton("Chỉ vị trí")
        self.btn_highlight_main.setObjectName("ghostBtn")
        self.btn_highlight_main.setIcon(icon_glyph("target", "#D4D4D8", 13))
        self.btn_highlight_main.setIconSize(QSize(13, 13))
        self.btn_highlight_main.hide()
        self.btn_highlight_main.clicked.connect(
            lambda: self.highlight_requested.emit(self._meta.highlight_bbox, self._meta.highlight_label)
            if self._meta.highlight_bbox
            else None
        )
        actions.addWidget(self.btn_highlight_main)

        self.btn_still_err = QPushButton("Chưa xử lý được")
        self.btn_still_err.setObjectName("ghostBtn")
        self.btn_still_err.clicked.connect(
            lambda: self.ask_submitted.emit(
                "Tôi đã thử nhưng vẫn chưa xử lý được, hãy kiểm tra lại màn hình hiện tại.", True
            )
        )
        self.btn_still_err.hide()
        actions.addWidget(self.btn_still_err)

        actions.addStretch(1)
        self.btn_it = QPushButton("Chuyển IT")
        self.btn_it.setObjectName("ghostBtn")
        self.btn_it.setIcon(icon_glyph("ticket", "#D4D4D8", 13))
        self.btn_it.setIconSize(QSize(13, 13))
        self.btn_it.clicked.connect(self.ticket_requested.emit)
        actions.addWidget(self.btn_it)
        ft_lay.addLayout(actions)

        self.attach_strip = QWidget()
        as_outer = QVBoxLayout(self.attach_strip)
        as_outer.setContentsMargins(2, 0, 2, 0)
        as_outer.setSpacing(4)

        as_top = QHBoxLayout()
        as_top.setContentsMargins(0, 0, 0, 0)
        as_top.setSpacing(6)
        self.attach_hint_lbl = QLabel("")
        self.attach_hint_lbl.setObjectName("attachHint")
        as_top.addWidget(self.attach_hint_lbl, 1)

        self.btn_clear_attach = QPushButton("Xóa hết")
        self.btn_clear_attach.setObjectName("linkBtn")
        self.btn_clear_attach.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_attach.clicked.connect(self.clear_attachments)
        as_top.addWidget(self.btn_clear_attach)
        as_outer.addLayout(as_top)

        self.attach_thumbs_lay = QHBoxLayout()
        self.attach_thumbs_lay.setContentsMargins(0, 0, 0, 0)
        self.attach_thumbs_lay.setSpacing(6)
        as_outer.addLayout(self.attach_thumbs_lay)

        self.attach_strip.hide()
        ft_lay.addWidget(self.attach_strip)

        self.composer = QFrame()
        self.composer.setObjectName("composerBox")
        comp_lay = QHBoxLayout(self.composer)
        comp_lay.setContentsMargins(5, 3, 4, 3)
        comp_lay.setSpacing(3)

        paste_shortcut = "⌘V" if sys.platform == "darwin" else "Ctrl+V"
        self.btn_attach = QPushButton()
        self.btn_attach.setObjectName("iconBtn")
        self.btn_attach.setFixedSize(26, 26)
        self.btn_attach.setIcon(icon_glyph("image", "#A1A1AA", 15))
        self.btn_attach.setIconSize(QSize(15, 15))
        self.btn_attach.setToolTip(f"Chọn ảnh gửi kèm (hoặc dán {paste_shortcut} / kéo-thả vào khung chat)")
        self.btn_attach.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_attach.clicked.connect(self._pick_image_files)
        comp_lay.addWidget(self.btn_attach)

        self.ask_input = ComposerLineEdit()
        self.ask_input.setObjectName("askInput")
        self.ask_input.setAcceptDrops(False)
        self.ask_input.setPlaceholderText(f"Hỏi hoặc dán ảnh ({paste_shortcut})...")
        self.ask_input.returnPressed.connect(self._submit_input)
        self.ask_input.image_pasted.connect(self.attach_image_bytes)
        self.ask_input.image_file_pasted.connect(self.attach_image_file)
        comp_lay.addWidget(self.ask_input, 1)

        self.btn_send = QPushButton()
        self.btn_send.setObjectName("sendBtn")
        self.btn_send.setFixedSize(26, 26)
        self.btn_send.setIcon(icon_glyph("send", "#09090B", 14))
        self.btn_send.setIconSize(QSize(14, 14))
        self.btn_send.clicked.connect(self._on_send_or_cancel)
        comp_lay.addWidget(self.btn_send)

        ft_lay.addWidget(self.composer)
        card_lay.addWidget(footer)
        outer.addWidget(self.card)

        self._open_group = QParallelAnimationGroup(self)
        self._anim_op = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim_pos = QPropertyAnimation(self, b"pos", self)
        self._open_group.addAnimation(self._anim_op)
        self._open_group.addAnimation(self._anim_pos)

        self._close_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._close_anim.setDuration(DUR_CLOSE_MS)
        self._close_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._close_anim.finished.connect(self._finish_close)

        self._render_timer = QTimer(self)
        self._render_timer.setInterval(40)
        self._render_timer.timeout.connect(self._flush_stream)

    def prewarm(self) -> None:
        self.ensurePolished()
        if self.layout():
            self.layout().activate()
        self._ensure_shadow_cache()
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
            self.hide()
            self.setWindowOpacity(1.0)
        self.capture_excluded = configure_hud_window(self, exclude_from_capture=True)

    def set_permission_warning(self, missing_screen: bool, missing_ax: bool) -> None:
        if not missing_screen and not missing_ax:
            self.perm_banner.hide()
            return
        if missing_screen and missing_ax:
            msg = "Chưa cấp quyền Ghi màn hình & Trợ năng"
        elif missing_screen:
            msg = "Chưa cấp quyền Ghi màn hình (Screen Recording)"
        else:
            msg = "Chưa cấp quyền Trợ năng (Accessibility)"
        self.perm_banner_lbl.setText(msg)
        self.perm_banner.show()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._shadow_cache = None

    def _ensure_shadow_cache(self) -> QPixmap:
        if self._shadow_cache is not None and self._shadow_cache.size() == self.size():
            return self._shadow_cache
        dpr = self.devicePixelRatioF() or 1.0
        pix = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
        pix.setDevicePixelRatio(dpr)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        base = QRectF(10.0, 8.0, self.width() - 20.0, self.height() - 20.0)
        for expand, dy, alpha in [(7.0, 4.0, 14), (5.0, 3.0, 24), (3.0, 2.0, 40), (1.5, 1.0, 62)]:
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(base.adjusted(-expand, -expand + dy, expand, expand + dy), 12.0 + expand, 12.0 + expand)
        p.end()
        self._shadow_cache = pix
        return pix

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.drawPixmap(0, 0, self._ensure_shadow_cache())

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.capture_excluded = configure_hud_window(self, exclude_from_capture=True)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close_animated()
            event.accept()
            return
        super().keyPressEvent(event)

    def compute_target_pos(self, bubble_geo) -> tuple[QPoint, int]:
        scr = QGuiApplication.screenAt(bubble_geo.center()) or QGuiApplication.primaryScreen()
        if not scr:
            return self.pos(), 0
        avail = scr.availableGeometry()
        gap = 8
        on_right = bubble_geo.center().x() > avail.center().x()
        x = (bubble_geo.left() - self.width() - gap) if on_right else (bubble_geo.right() + gap)
        y = min(max(avail.top() + 8, bubble_geo.top() - 36), avail.bottom() - self.height() - 8)
        x = min(max(avail.left() + 6, x), avail.right() - self.width() - 6)
        slide_dx = 10 if on_right else -10
        return QPoint(x, y), slide_dx

    def position_near_bubble(self, bubble_geo) -> None:
        target, _ = self.compute_target_pos(bubble_geo)
        self.move(target)

    def open_near_bubble(self, bubble_geo) -> None:
        self._close_anim.stop()
        if self.isVisible() and self.windowOpacity() > 0.95:
            self.raise_()
            return

        target, slide_dx = self.compute_target_pos(bubble_geo)
        if not animations_enabled():
            self.setWindowOpacity(1.0)
            self.move(target)
            self.show()
            self.raise_()
            return

        self._open_group.stop()
        start_pos = QPoint(target.x() + slide_dx, target.y())
        self.setWindowOpacity(0.0)
        self.move(start_pos)
        self.show()
        self.raise_()

        self._anim_op.setDuration(DUR_OPEN_MS)
        self._anim_op.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim_op.setStartValue(0.0)
        self._anim_op.setEndValue(1.0)

        self._anim_pos.setDuration(DUR_OPEN_MS)
        self._anim_pos.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim_pos.setStartValue(start_pos)
        self._anim_pos.setEndValue(target)
        self._open_group.start()

    def close_animated(self) -> None:
        self._open_group.stop()
        if not self.isVisible() or not animations_enabled():
            self._finish_close()
            return
        self._close_anim.stop()
        self._close_anim.setStartValue(self.windowOpacity())
        self._close_anim.setEndValue(0.0)
        self._close_anim.start()

    def _finish_close(self) -> None:
        self.skeleton.stop()
        self.hide()
        self.setWindowOpacity(1.0)

    def focus_input(self, bubble_geo=None) -> None:
        if bubble_geo is not None:
            self.open_near_bubble(bubble_geo)
        else:
            self.show()
            self.raise_()
        self.activateWindow()
        self.ask_input.setFocus()

    def is_showing_home(self) -> bool:
        return self.stack.currentWidget() is self.home_view

    def show_home(self, headline: str = "", is_error: bool = False) -> None:
        self._render_timer.stop()
        self.skeleton.stop()
        self._busy = False
        self.step_card.hide()
        self.ctx_banner.hide()
        self.btn_highlight_main.hide()
        self.btn_still_err.hide()
        self.btn_quick_error_mini.hide()
        self.set_it_alert(False)

        self.btn_send.setObjectName("sendBtn")
        self.btn_send.setIcon(icon_glyph("send", "#09090B", 14))
        self.btn_send.style().unpolish(self.btn_send)
        self.btn_send.style().polish(self.btn_send)

        if headline:
            self.home_headline.setText(headline)
        self.home_sub_lbl.setText(
            "Phát hiện thông báo lỗi — bấm Kiểm tra lỗi nhanh để phân tích ngay."
            if is_error
            else "Chọn câu gợi ý bên dưới hoặc bấm Kiểm tra lỗi nhanh."
        )
        self.status_dot.set_mode("error" if is_error else "idle")
        self.stack.setCurrentWidget(self.home_view)

    def show_update_banner(self, version: str, notes: str = "", ready: bool = True) -> None:
        v = (version or "").strip()
        if not v:
            self.hide_update_banner()
            return
        self.update_banner_lbl.setText("Có phiên bản mới")
        self.update_banner_lbl.setToolTip("Có phiên bản mới, cập nhật ngay")
        self.btn_update_now.setEnabled(True)
        self.btn_update_now.setText("Cập nhật ngay")
        self.update_banner.show()

    def set_update_download_progress(self, pct: int) -> None:
        self.btn_update_now.setEnabled(False)
        self.btn_update_now.setText(f"Đang tải {max(0, min(100, int(pct)))}%")

    def hide_update_banner(self) -> None:
        self.update_banner.hide()

    def _on_dismiss_update(self) -> None:
        self.update_banner.hide()
        self.dismiss_update_requested.emit()

    def show_context_changed_banner(self, new_screen_desc: str) -> None:
        fm = self.ctx_banner_lbl.fontMetrics()
        max_w = max(140, self.width() - 150)
        msg = f"Cửa sổ mới · {new_screen_desc}"
        self.ctx_banner_lbl.setText(fm.elidedText(msg, Qt.TextElideMode.ElideRight, max_w))
        self.ctx_banner_lbl.setToolTip(msg)
        self.ctx_banner.show()

    def hide_context_changed_banner(self) -> None:
        self.ctx_banner.hide()

    def set_suggestions(self, items: list[SuggestionItem], status_note: str = "") -> None:
        self._suggestions = list(items)
        while self.suggest_box.count():
            child = self.suggest_box.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        fm = self.fontMetrics()
        max_w = max(220, self.width() - 96)
        for it in self._suggestions:
            display = fm.elidedText(it.label, Qt.TextElideMode.ElideRight, max_w)
            btn = QPushButton(display)
            btn.setObjectName("suggestBtn")
            btn.setIcon(icon_glyph("chevron_right", "#71717A", 13))
            btn.setIconSize(QSize(13, 13))
            btn.setToolTip(it.prompt)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, p=it.prompt: self.suggestion_clicked.emit(p))
            self.suggest_box.addWidget(btn)

        if status_note:
            self.suggest_status_lbl.setText(status_note)
            self.suggest_status_lbl.show()
        else:
            self.suggest_status_lbl.hide()

    def set_suggest_status(self, note: str) -> None:
        if note:
            self.suggest_status_lbl.setText(note)
            self.suggest_status_lbl.show()
        else:
            self.suggest_status_lbl.hide()

    def set_context_summary(self, text: str, is_error: bool = False) -> None:
        self._is_error_ctx = is_error
        fm = self.ctx_lbl.fontMetrics()
        max_w = max(180, self.width() - 150)
        self.ctx_lbl.setText(fm.elidedText(text, Qt.TextElideMode.ElideRight, max_w))
        self.ctx_lbl.setToolTip(text)
        if not self._busy:
            self.status_dot.set_mode("error" if is_error else "idle")

    def set_status(self, text: str) -> None:
        if text and not self._has_first_token:
            self.skeleton.set_status(text)

    def reset_stream_for_tool(self, status_text: str = "Đang chẩn đoán hệ thống...") -> None:
        if not self._busy:
            return
        self._raw_stream = ""
        self._has_first_token = False
        self._dirty = False
        self.viewer.clear()
        self.skeleton.start(status_text)
        self.stack.setCurrentWidget(self.skeleton)

    def begin_turn(self, status_text: str = "Đang đọc ngữ cảnh màn hình...") -> None:
        self._busy = True
        self._raw_stream = ""
        self._has_first_token = False
        self._dirty = False
        self._meta = AssistantMeta()
        self.viewer.clear()
        self.ctx_banner.hide()
        self.step_card.hide()
        self.btn_highlight_main.hide()
        self.btn_still_err.hide()
        self.btn_quick_error_mini.show()
        self.set_it_alert(False)

        self.status_dot.set_mode("busy")
        self.skeleton.start(status_text)
        self.stack.setCurrentWidget(self.skeleton)

        self.btn_send.setObjectName("stopBtn")
        self.btn_send.setIcon(icon_glyph("stop", "#F4F4F5", 13))
        self.btn_send.style().unpolish(self.btn_send)
        self.btn_send.style().polish(self.btn_send)
        self._render_timer.start()

    def append_token(self, piece: str) -> None:
        self._raw_stream += piece
        self._dirty = True

    def _flush_stream(self) -> None:
        if not self._dirty:
            return
        self._dirty = False
        visible, _ = split_response_meta(self._raw_stream)
        if visible and not self._has_first_token:
            self._has_first_token = True
            self.skeleton.stop()
            self.stack.setCurrentWidget(self.viewer)
        if self._has_first_token:
            sb = self.viewer.verticalScrollBar()
            at_bottom = sb.value() >= sb.maximum() - 24
            self.viewer.setMarkdown(visible)
            if at_bottom:
                sb.setValue(sb.maximum())

    def finish_turn(self, full_text: str, error_msg: str = "") -> AssistantMeta:
        self._render_timer.stop()
        self.skeleton.stop()
        self._busy = False
        self.stack.setCurrentWidget(self.viewer)
        self.status_dot.set_mode("error" if self._is_error_ctx else "idle")
        self.btn_quick_error_mini.show()
        self.btn_still_err.show()

        self.btn_send.setObjectName("sendBtn")
        self.btn_send.setIcon(icon_glyph("send", "#09090B", 14))
        self.btn_send.style().unpolish(self.btn_send)
        self.btn_send.style().polish(self.btn_send)

        if error_msg:
            self.viewer.setMarkdown(f"### Không thể hoàn tất yêu cầu\n\n{error_msg}")
            self.set_it_alert(False)
            return AssistantMeta()

        raw = full_text or self._raw_stream
        visible, meta = split_response_meta(raw)
        self._meta = meta
        self.viewer.setMarkdown(visible or "_(Không có nội dung phản hồi)_")
        self.set_it_alert(meta.needs_it)

        if meta.steps:
            self._steps = meta.steps
            self._step_idx = 0
            self._refresh_step_card()
            self.step_card.show()
            self.btn_highlight_main.hide()
        else:
            self._steps = []
            self.step_card.hide()
            self.btn_highlight_main.setVisible(meta.highlight_bbox is not None)
        return meta

    def set_it_alert(self, urgent: bool) -> None:
        self.btn_it.setObjectName("itBtnAlert" if urgent else "ghostBtn")
        self.btn_it.setIcon(icon_glyph("ticket", "#FBBF24" if urgent else "#D4D4D8", 13))
        self.btn_it.style().unpolish(self.btn_it)
        self.btn_it.style().polish(self.btn_it)

    def _refresh_step_card(self) -> None:
        if not self._steps:
            self.step_card.hide()
            return
        st = self._steps[self._step_idx]
        self.step_idx_lbl.setText(f"BƯỚC {self._step_idx + 1:02d}/{len(self._steps):02d}")
        self.step_title_lbl.setText(st.title)
        self.step_detail_lbl.setText(st.detail or "")
        self.step_detail_lbl.setVisible(bool(st.detail))

        tgt = normalize_settings_target(st.open_uri) if st.open_uri else None
        self.btn_open_setting.setVisible(tgt is not None)
        if tgt is not None:
            self.btn_open_setting.setToolTip(tgt.label)

        bbox = st.bbox or (self._meta.highlight_bbox if self._step_idx == 0 else None)
        self.btn_point.setVisible(bbox is not None)
        self.btn_prev_step.setVisible(len(self._steps) > 1)
        self.btn_prev_step.setEnabled(self._step_idx > 0)

    def _move_step(self, delta: int) -> None:
        if not self._steps:
            return
        self._step_idx = min(max(0, self._step_idx + delta), len(self._steps) - 1)
        self._refresh_step_card()

    def _on_open_step_uri(self) -> None:
        if self._steps:
            uri = self._steps[self._step_idx].open_uri
            if uri:
                self.open_uri_requested.emit(uri)

    def _on_point_step(self) -> None:
        if not self._steps:
            return
        st = self._steps[self._step_idx]
        bbox = st.bbox or self._meta.highlight_bbox
        if bbox:
            self.highlight_requested.emit(bbox, st.title)

    def _on_verify_step(self) -> None:
        if not self._steps:
            return
        st = self._steps[self._step_idx]
        nxt = self._steps[self._step_idx + 1].title if (self._step_idx + 1) < len(self._steps) else "(bước cuối)"
        summary = (
            f"Người dùng vừa bấm 'Hoàn tất bước' ở Bước {self._step_idx + 1}/{len(self._steps)}: {st.title!r}. "
            f"Bước dự kiến tiếp theo: {nxt!r}. Hãy nhìn ảnh màn hình mới chụp để kiểm tra họ đã làm đúng bước vừa rồi chưa; "
            f"nếu đúng thì hướng dẫn tiếp từ bước kế (trả lại danh sách `steps` còn lại trong `screenhelper-meta`), "
            f"nếu chưa đúng hoặc xuất hiện lỗi mới thì chỉ rõ cần sửa gì."
        )
        self.step_verify_requested.emit(self._step_idx, summary)

    def attachment_count(self) -> int:
        return len(self._attachments)

    def _set_drag_over(self, active: bool) -> None:
        val = "true" if active else "false"
        if self.card.property("dragOver") == val:
            return
        self.card.setProperty("dragOver", val)
        self.composer.setProperty("dragOver", val)
        for w in (self.card, self.composer):
            w.style().unpolish(w)
            w.style().polish(w)

    def _mime_has_supported_image(self, md) -> bool:
        if md is None:
            return False
        if md.hasImage():
            return True
        if md.hasUrls():
            return any(
                u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in ALLOWED_IMAGE_EXTS
                for u in md.urls()
            )
        return False

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._mime_has_supported_image(event.mimeData()):
            self._set_drag_over(True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, _event) -> None:  # noqa: N802
        self._set_drag_over(False)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._set_drag_over(False)
        md = event.mimeData()
        added = False
        if md.hasUrls():
            for u in md.urls():
                if u.isLocalFile():
                    local = u.toLocalFile()
                    if Path(local).suffix.lower() in ALLOWED_IMAGE_EXTS:
                        if self.attach_image_file(local):
                            added = True
        elif md.hasImage():
            qimg = QImage(md.imageData())
            if not qimg.isNull():
                data = _qimage_to_png_bytes(qimg)
                if data and self.attach_image_bytes("Ảnh kéo thả", data):
                    added = True
        if added:
            event.acceptProposedAction()
            self.ask_input.setFocus()
        else:
            event.ignore()

    def _pick_image_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn ảnh gửi kèm",
            "",
            "Hình ảnh (*.png *.jpg *.jpeg *.bmp *.webp *.gif)",
        )
        for path in paths:
            self.attach_image_file(path)
        if paths:
            self.ask_input.setFocus()

    def attach_image_file(self, path: str) -> bool:
        p = Path(path)
        if p.suffix.lower() not in ALLOWED_IMAGE_EXTS:
            self._show_attach_warning("Chỉ hỗ trợ ảnh PNG, JPG, BMP, WebP hoặc GIF.")
            return False
        try:
            size = p.stat().st_size
            if size <= 0 or size > MAX_IMAGE_FILE_BYTES:
                self._show_attach_warning("Ảnh quá lớn (tối đa 15 MB mỗi ảnh).")
                return False
            raw = p.read_bytes()
        except Exception:
            self._show_attach_warning(f"Không đọc được ảnh: {p.name}")
            return False
        return self.attach_image_bytes(p.name, raw)

    def attach_image_bytes(self, label: str, raw_bytes: bytes) -> bool:
        if len(self._attachments) >= MAX_ATTACHMENTS:
            self._show_attach_warning(f"Tối đa {MAX_ATTACHMENTS} ảnh mỗi lượt hỏi.")
            return False
        if not raw_bytes or len(raw_bytes) > MAX_IMAGE_FILE_BYTES:
            self._show_attach_warning("Dữ liệu ảnh không hợp lệ hoặc vượt quá 15 MB.")
            return False
        thumb = _make_rounded_thumb(raw_bytes, size=44)
        if thumb is None:
            self._show_attach_warning("Không đọc được định dạng ảnh.")
            return False
        if label in ("Ảnh dán", "Ảnh kéo thả"):
            self._paste_seq += 1
            label = f"{label} {self._paste_seq}"
        self._attachments.append((label, raw_bytes, thumb))
        self._refresh_attach_strip()
        return True

    def remove_attachment(self, index: int) -> None:
        if 0 <= index < len(self._attachments):
            self._attachments.pop(index)
            self._refresh_attach_strip()

    def clear_attachments(self) -> None:
        self._attachments.clear()
        self._refresh_attach_strip()

    def _show_attach_warning(self, msg: str) -> None:
        self.btn_clear_attach.hide()
        self.attach_hint_lbl.setStyleSheet("color: #FBBF24; font-size: 11px; background: transparent;")
        self.attach_hint_lbl.setText(msg)
        self.attach_strip.show()

    def _refresh_attach_strip(self) -> None:
        while self.attach_thumbs_lay.count():
            item = self.attach_thumbs_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        count = len(self._attachments)
        if count == 0:
            self.attach_hint_lbl.setText("")
            self.attach_strip.hide()
            return

        self.attach_hint_lbl.setStyleSheet("color: #8A8A96; font-size: 11px; background: transparent;")
        self.attach_hint_lbl.setText(f"{count} ảnh đính kèm · Ưu tiên gửi ảnh này")
        self.btn_clear_attach.setVisible(count > 1)

        for idx, (label, _raw, pix) in enumerate(self._attachments):
            holder = QWidget()
            holder.setFixedSize(48, 48)
            img_lbl = QLabel(holder)
            img_lbl.setPixmap(pix)
            img_lbl.setGeometry(0, 4, 44, 44)
            img_lbl.setToolTip(label)

            rm = QPushButton("×", holder)
            rm.setObjectName("thumbRemoveBtn")
            rm.setGeometry(31, 0, 17, 17)
            rm.setCursor(Qt.CursorShape.PointingHandCursor)
            rm.setToolTip("Gỡ ảnh")
            rm.clicked.connect(lambda _c=False, i=idx: self.remove_attachment(i))
            self.attach_thumbs_lay.addWidget(holder)

        self.attach_thumbs_lay.addStretch(1)
        self.attach_strip.show()

    def _on_send_or_cancel(self) -> None:
        if self._busy:
            self.cancel_requested.emit()
        else:
            self._submit_input()

    def _submit_input(self) -> None:
        if self._busy:
            return
        txt = self.ask_input.text().strip()
        if self._attachments:
            items = [(lbl, data) for lbl, data, _ in self._attachments]
            self.ask_input.clear()
            self.clear_attachments()
            self.ask_with_images_submitted.emit(txt or DEFAULT_IMAGE_PROMPT, items)
            return
        if not txt:
            return
        self.ask_input.clear()
        self.ask_submitted.emit(txt, False)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 48:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802
        self._drag_offset = None
