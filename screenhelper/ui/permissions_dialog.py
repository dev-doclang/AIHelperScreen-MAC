"""Hộp thoại kiểm tra & hướng dẫn cấp quyền TCC trên macOS (Screen Recording & Accessibility)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from ..capture.permissions import (
    PermissionStatus,
    check_permissions,
    is_accessibility_trusted,
    is_screen_recording_granted,
    open_accessibility_settings,
    open_screen_recording_settings,
)
from ..config import APP_DISPLAY_NAME
from .icons import make_app_icon

PERM_QSS = """
QDialog {
    background-color: #111114;
    color: #F4F4F5;
    font-family: ".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue", "Segoe UI";
}
QLabel#titleLbl { color: #FAFAFA; font-size: 15px; font-weight: 600; }
QLabel#descLbl { color: #A1A1AA; font-size: 12px; }
QFrame#permCard {
    background-color: #16161C;
    border: 1px solid #23232C;
    border-radius: 9px;
}
QLabel#permName { color: #F4F4F5; font-size: 13px; font-weight: 600; }
QLabel#permHint { color: #8A8A96; font-size: 11.5px; }
QLabel#badgeOk {
    background-color: #0E291E;
    color: #34D399;
    border: 1px solid #1E4D38;
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#badgeMissing {
    background-color: #291D0E;
    color: #FBBF24;
    border: 1px solid #573B16;
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton {
    background-color: #1D1D24;
    color: #E4E4E7;
    border: 1px solid #2E2E38;
    border-radius: 7px;
    padding: 6px 12px;
    font-size: 12px;
}
QPushButton:hover { background-color: #26262F; }
QPushButton#primaryBtn {
    background-color: #F4F4F5;
    color: #09090B;
    border: none;
    font-weight: 600;
}
"""


class PermissionsDialog(QDialog):
    """Hướng dẫn người dùng bật 2 quyền chuẩn của macOS cho AI Screen Helper."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowCloseButtonHint,
        )
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowTitle(f"Quyền truy cập macOS — {APP_DISPLAY_NAME}")
        self.setWindowIcon(make_app_icon(64))
        self.setFixedWidth(476)
        self.setStyleSheet(PERM_QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        title = QLabel("Cấp quyền cho AI Screen Helper trên macOS")
        title.setObjectName("titleLbl")
        root.addWidget(title)

        desc = QLabel(
            "macOS yêu cầu bạn gạt công tắc cho phép ứng dụng đọc cửa sổ và chụp ảnh màn hình trong RAM khi bạn bấm Kiểm tra lỗi nhanh (ảnh không bao giờ lưu ra ổ đĩa)."
        )
        desc.setObjectName("descLbl")
        desc.setWordWrap(True)
        root.addWidget(desc)

        # 1. Screen Recording
        sr_card = QFrame()
        sr_card.setObjectName("permCard")
        sr_lay = QVBoxLayout(sr_card)
        sr_lay.setContentsMargins(14, 11, 14, 11)
        sr_lay.setSpacing(6)

        sr_top = QHBoxLayout()
        sr_name = QLabel("1. Ghi màn hình (Screen Recording)")
        sr_name.setObjectName("permName")
        sr_top.addWidget(sr_name, 1)
        self.sr_badge = QLabel("")
        sr_top.addWidget(self.sr_badge)
        sr_lay.addLayout(sr_top)

        sr_hint = QLabel("Cho phép chụp ảnh cửa sổ đang mở để AI nhìn thấy thông báo lỗi.")
        sr_hint.setObjectName("permHint")
        sr_hint.setWordWrap(True)
        sr_lay.addWidget(sr_hint)

        sr_btn_row = QHBoxLayout()
        sr_btn_row.addStretch(1)
        self.btn_sr = QPushButton("Mở cài đặt Ghi màn hình")
        self.btn_sr.clicked.connect(self._request_screen_recording)
        sr_btn_row.addWidget(self.btn_sr)
        sr_lay.addLayout(sr_btn_row)
        root.addWidget(sr_card)

        # 2. Accessibility
        ax_card = QFrame()
        ax_card.setObjectName("permCard")
        ax_lay = QVBoxLayout(ax_card)
        ax_lay.setContentsMargins(14, 11, 14, 11)
        ax_lay.setSpacing(6)

        ax_top = QHBoxLayout()
        ax_name = QLabel("2. Trợ năng (Accessibility)")
        ax_name.setObjectName("permName")
        ax_top.addWidget(ax_name, 1)
        self.ax_badge = QLabel("")
        ax_top.addWidget(self.ax_badge)
        ax_lay.addLayout(ax_top)

        ax_hint = QLabel("Cho phép đọc tiêu đề cửa sổ, nội dung hộp thoại lỗi và gợi ý thông minh tức thì.")
        ax_hint.setObjectName("permHint")
        ax_hint.setWordWrap(True)
        ax_lay.addWidget(ax_hint)

        ax_btn_row = QHBoxLayout()
        ax_btn_row.addStretch(1)
        self.btn_ax = QPushButton("Mở cài đặt Trợ năng")
        self.btn_ax.clicked.connect(self._request_accessibility)
        ax_btn_row.addWidget(self.btn_ax)
        ax_lay.addLayout(ax_btn_row)
        root.addWidget(ax_card)

        note = QLabel(
            "Mẹo: Sau khi bật công tắc Screen Recording trong System Settings, nếu macOS hỏi 'Quit & Reopen' thì bạn hãy bấm xác nhận để quyền có hiệu lực ngay."
        )
        note.setObjectName("permHint")
        note.setWordWrap(True)
        root.addWidget(note)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_close = QPushButton("Đóng")
        btn_close.setObjectName("primaryBtn")
        btn_close.setDefault(True)
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_close)
        root.addLayout(btns)

        self._poll = QTimer(self)
        self._poll.setInterval(1200)
        self._poll.timeout.connect(self.refresh_status)
        self.refresh_status()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._poll.start()
        self.raise_()
        self.activateWindow()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._poll.stop()
        super().hideEvent(event)

    def refresh_status(self) -> PermissionStatus:
        st = check_permissions()
        self._apply_badge(self.sr_badge, st.screen_recording)
        self._apply_badge(self.ax_badge, st.accessibility)
        return st

    @staticmethod
    def _apply_badge(lbl: QLabel, ok: bool) -> None:
        lbl.setText("Đã cấp" if ok else "Chưa cấp")
        lbl.setObjectName("badgeOk" if ok else "badgeMissing")
        lbl.style().unpolish(lbl)
        lbl.style().polish(lbl)

    def _request_screen_recording(self) -> None:
        is_screen_recording_granted(prompt=True)
        open_screen_recording_settings()
        self.refresh_status()

    def _request_accessibility(self) -> None:
        is_accessibility_trusted(prompt=True)
        open_accessibility_settings()
        self.refresh_status()
