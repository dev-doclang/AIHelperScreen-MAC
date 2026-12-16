"""Hộp thoại Giới thiệu trên macOS — thông tin tác giả, phiên bản và cấu hình máy Mac đang chạy."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from ..config import APP_DISPLAY_NAME, APP_VERSION
from ..env.discovery import EnvProfile, get_cached_env, quick_machine_summary
from .icons import make_app_icon

AUTHOR_NAME = "Độc Lang"
AUTHOR_ORG = "Phòng CNTT"
AUTHOR_EMAIL = "dev.doclang@gmail.com"

ABOUT_DARK_QSS = """
QDialog {
    background-color: #111114;
    color: #F4F4F5;
    font-family: ".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue", "Segoe UI";
}
QLabel#appTitle {
    color: #FAFAFA;
    font-size: 16px;
    font-weight: 600;
}
QLabel#versionBadge {
    color: #D4D4D8;
    background-color: #1B1B22;
    border: 1px solid #2A2A34;
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 500;
}
QLabel#sectionTitle {
    color: #71717A;
    font-size: 10.5px;
    font-weight: 600;
}
QLabel#rowKey {
    color: #9A9AA6;
    font-size: 12px;
}
QLabel#rowVal {
    color: #F4F4F5;
    font-size: 12px;
}
QLabel#rowLink {
    color: #93C5FD;
    font-size: 12px;
}
QFrame#sectionCard {
    background-color: #16161C;
    border: 1px solid #23232C;
    border-radius: 9px;
}
QFrame#hairline {
    background-color: #202027;
    max-height: 1px;
    border: none;
}
QPushButton {
    background-color: #1D1D24;
    color: #E4E4E7;
    border: 1px solid #2E2E38;
    border-radius: 7px;
    padding: 6px 14px;
    font-size: 12px;
}
QPushButton:hover { background-color: #26262F; }
QPushButton#primaryBtn {
    background-color: #F4F4F5;
    color: #09090B;
    border: none;
    font-weight: 600;
}
QPushButton#primaryBtn:hover { background-color: #E4E4E7; }
"""


def collect_brief_machine_info(env: EnvProfile | None = None) -> list[tuple[str, str]]:
    """Thu thập nhanh thông tin sơ lược của máy Mac (< 2ms, không chặn luồng UI)."""
    info = quick_machine_summary(env)
    rows: list[tuple[str, str]] = [
        ("Tên máy", info["hostname"]),
        ("Tài khoản", info["user"]),
        ("Hệ điều hành", info["os"]),
        ("IP nội bộ", info["ip"]),
        ("Chip xử lý", info["cpu"]),
        ("RAM", info["ram"]),
    ]
    if info["domain"] and info["domain"] != "—":
        rows.append(("Domain", info["domain"]))
    return rows


def format_about_summary(env: EnvProfile | None = None) -> str:
    lines = [
        f"{APP_DISPLAY_NAME} (macOS) v{APP_VERSION}",
        f"Tác giả: {AUTHOR_NAME}",
        f"Đơn vị: {AUTHOR_ORG}",
        f"Email: {AUTHOR_EMAIL}",
        "",
        "Thông tin máy đang chạy:",
    ]
    for k, v in collect_brief_machine_info(env):
        lines.append(f"- {k}: {v}")
    return "\n".join(lines)


class AboutDialog(QDialog):
    def __init__(self, env: EnvProfile | None = None) -> None:
        super().__init__(
            None,
            Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowCloseButtonHint,
        )
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowTitle(f"Giới thiệu — {APP_DISPLAY_NAME}")
        self.setWindowIcon(make_app_icon(64))
        self.setFixedWidth(468)
        self.setStyleSheet(ABOUT_DARK_QSS)

        self._env = env if env is not None else get_cached_env()
        self._machine_rows = collect_brief_machine_info(self._env)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(make_app_icon(44).pixmap(44, 44))
        icon_lbl.setFixedSize(44, 44)
        header.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        name_lbl = QLabel(APP_DISPLAY_NAME)
        name_lbl.setObjectName("appTitle")
        title_col.addWidget(name_lbl)

        ver_row = QHBoxLayout()
        ver_row.setSpacing(6)
        ver_badge = QLabel(f"Phiên bản {APP_VERSION} · macOS Apple Silicon")
        ver_badge.setObjectName("versionBadge")
        ver_row.addWidget(ver_badge)
        ver_row.addStretch(1)
        title_col.addLayout(ver_row)
        header.addLayout(title_col, 1)
        root.addLayout(header)

        div = QFrame()
        div.setObjectName("hairline")
        div.setFrameShape(QFrame.Shape.HLine)
        root.addWidget(div)

        author_title = QLabel("THÔNG TIN TÁC GIẢ")
        author_title.setObjectName("sectionTitle")
        root.addWidget(author_title)

        author_card = QFrame()
        author_card.setObjectName("sectionCard")
        author_form = QFormLayout(author_card)
        author_form.setContentsMargins(14, 10, 14, 10)
        author_form.setHorizontalSpacing(16)
        author_form.setVerticalSpacing(6)
        author_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        ak1 = QLabel("Phát triển bởi")
        ak1.setObjectName("rowKey")
        ak1.setMinimumWidth(96)
        av1 = QLabel(AUTHOR_NAME)
        av1.setObjectName("rowVal")
        av1.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        author_form.addRow(ak1, av1)

        ak_org = QLabel("Đơn vị")
        ak_org.setObjectName("rowKey")
        ak_org.setMinimumWidth(96)
        av_org = QLabel(AUTHOR_ORG)
        av_org.setObjectName("rowVal")
        av_org.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        author_form.addRow(ak_org, av_org)

        ak2 = QLabel("Liên hệ")
        ak2.setObjectName("rowKey")
        ak2.setMinimumWidth(96)
        av2 = QLabel(f'<a href="mailto:{AUTHOR_EMAIL}" style="color:#93C5FD;text-decoration:none;">{AUTHOR_EMAIL}</a>')
        av2.setObjectName("rowLink")
        av2.setOpenExternalLinks(True)
        av2.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        author_form.addRow(ak2, av2)
        root.addWidget(author_card)

        sys_title = QLabel("MÁY ĐANG CHẠY")
        sys_title.setObjectName("sectionTitle")
        root.addWidget(sys_title)

        sys_card = QFrame()
        sys_card.setObjectName("sectionCard")
        sys_form = QFormLayout(sys_card)
        sys_form.setContentsMargins(14, 10, 14, 10)
        sys_form.setHorizontalSpacing(16)
        sys_form.setVerticalSpacing(6)
        sys_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        for key, val in self._machine_rows:
            k_lbl = QLabel(key)
            k_lbl.setObjectName("rowKey")
            k_lbl.setMinimumWidth(96)
            v_lbl = QLabel(val)
            v_lbl.setObjectName("rowVal")
            v_lbl.setWordWrap(True)
            v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            sys_form.addRow(k_lbl, v_lbl)
        root.addWidget(sys_card)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_copy = QPushButton("Sao chép thông tin")
        self.btn_copy.clicked.connect(self._copy_info)
        btns.addWidget(self.btn_copy)
        btns.addStretch(1)

        btn_close = QPushButton("Đóng")
        btn_close.setObjectName("primaryBtn")
        btn_close.setDefault(True)
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_close)
        root.addLayout(btns)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.raise_()
        self.activateWindow()

    def summary_text(self) -> str:
        return format_about_summary(self._env)

    def _copy_info(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.summary_text())
        self.btn_copy.setText("Đã sao chép")
        self.btn_copy.setEnabled(False)
        QTimer.singleShot(1400, self._restore_copy_btn)

    def _restore_copy_btn(self) -> None:
        self.btn_copy.setText("Sao chép thông tin")
        self.btn_copy.setEnabled(True)
