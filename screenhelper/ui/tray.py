"""Biểu tượng thanh Menu Bar macOS & tự khởi động khi đăng nhập qua LaunchAgent (không cần Admin)."""
from __future__ import annotations

from pathlib import Path
import plistlib
import sys

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..config import APP_DISPLAY_NAME, BUNDLE_IDENTIFIER, bundle_root
from .bubble import MENU_QSS
from .icons import make_menubar_icon

LAUNCH_AGENT_LABEL = BUNDLE_IDENTIFIER


def launch_agent_plist_path(home_dir: Path | None = None) -> Path:
    base = home_dir or Path.home()
    return base / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"


def build_launch_agent_dict(program_args: list[str] | None = None) -> dict:
    if program_args is None:
        broot = bundle_root()
        if broot is not None:
            exe = broot / "Contents" / "MacOS" / "AIScreenHelper"
            program_args = [str(exe)]
        elif getattr(sys, "frozen", False):
            program_args = [str(Path(sys.executable).resolve())]
        else:
            main_py = Path(__file__).resolve().parent.parent.parent / "main.py"
            program_args = [str(Path(sys.executable).resolve()), str(main_py)]
    return {
        "Label": LAUNCH_AGENT_LABEL,
        "ProgramArguments": program_args,
        "RunAtLoad": True,
        "KeepAlive": False,
        "ProcessType": "Interactive",
    }


def is_autostart_enabled(home_dir: Path | None = None) -> bool:
    p = launch_agent_plist_path(home_dir)
    return p.is_file()


def set_autostart(enabled: bool, home_dir: Path | None = None, program_args: list[str] | None = None) -> bool:
    p = launch_agent_plist_path(home_dir)
    try:
        if enabled:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(plistlib.dumps(build_launch_agent_dict(program_args)))
        else:
            if p.is_file():
                p.unlink()
        return True
    except Exception:
        return False


class TrayController(QObject):
    inspect_requested = Signal()
    quick_ask_requested = Signal()
    topic_requested = Signal(str)
    settings_requested = Signal()
    permissions_requested = Signal()
    about_requested = Signal()
    check_update_requested = Signal()
    apply_update_requested = Signal()
    balloon_clicked = Signal()
    sync_requested = Signal()
    toggle_bubble_requested = Signal()
    quit_requested = Signal()

    def __init__(self, icon: QIcon | None = None, allow_local_settings: bool = True, has_central: bool = False) -> None:
        super().__init__()
        tray_icon = make_menubar_icon(18) if sys.platform == "darwin" else (icon or make_menubar_icon(18))
        self.tray = QSystemTrayIcon(tray_icon, self)
        self.tray.setToolTip(APP_DISPLAY_NAME)

        self._update_version: str = ""

        menu = QMenu()
        if sys.platform != "darwin":
            menu.setStyleSheet(MENU_QSS)

        a_scan = QAction("Đọc màn hình hiện tại", menu)
        a_scan.triggered.connect(self.inspect_requested.emit)
        menu.addAction(a_scan)

        a_ask = QAction("Đặt câu hỏi nhanh...", menu)
        a_ask.triggered.connect(self.quick_ask_requested.emit)
        menu.addAction(a_ask)

        menu.addSeparator()
        for label, topic in [
            ("Chẩn đoán Máy in", "printer"),
            ("Kiểm tra kết nối VPN", "vpn"),
            ("Bản quyền Word / Office", "office"),
            ("Kiểm tra Mạng & Internet", "network"),
        ]:
            act = QAction(label, menu)
            act.triggered.connect(lambda _c=False, t=topic: self.topic_requested.emit(t))
            menu.addAction(act)

        menu.addSeparator()
        a_bubble = QAction("Hiện / Ẩn nút nổi", menu)
        a_bubble.triggered.connect(self.toggle_bubble_requested.emit)
        menu.addAction(a_bubble)

        self.a_autostart = QAction("Khởi động cùng macOS", menu)
        self.a_autostart.setCheckable(True)
        self.a_autostart.setChecked(is_autostart_enabled())
        self.a_autostart.toggled.connect(lambda checked: set_autostart(checked))
        menu.addAction(self.a_autostart)

        self.a_sync = QAction("Đồng bộ nguồn tập trung", menu)
        self.a_sync.triggered.connect(self.sync_requested.emit)
        self.a_sync.setVisible(has_central)
        menu.addAction(self.a_sync)

        self.a_cfg = QAction("Cấu hình kết nối AI...", menu)
        self.a_cfg.triggered.connect(self.settings_requested.emit)
        self.a_cfg.setVisible(allow_local_settings)
        menu.addAction(self.a_cfg)

        a_perm = QAction("Quyền truy cập macOS...", menu)
        a_perm.triggered.connect(self.permissions_requested.emit)
        menu.addAction(a_perm)

        menu.addSeparator()
        self.a_update = QAction("Kiểm tra cập nhật...", menu)
        self.a_update.triggered.connect(self._on_update_action)
        menu.addAction(self.a_update)

        a_about = QAction("Giới thiệu...", menu)
        a_about.triggered.connect(self.about_requested.emit)
        menu.addAction(a_about)

        a_quit = QAction("Thoát", menu)
        a_quit.triggered.connect(self.quit_requested.emit)
        menu.addAction(a_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_activated)
        self.tray.messageClicked.connect(self.balloon_clicked.emit)

    def _on_update_action(self) -> None:
        if self._update_version:
            self.apply_update_requested.emit()
        else:
            self.check_update_requested.emit()

    def set_update_available(self, version: str | None) -> None:
        v = (version or "").strip()
        self._update_version = v
        if v:
            self.a_update.setText("Có phiên bản mới, cập nhật ngay")
            self.tray.setToolTip(f"{APP_DISPLAY_NAME} — Có phiên bản mới, cập nhật ngay")
        else:
            self.a_update.setText("Kiểm tra cập nhật...")
            self.tray.setToolTip(APP_DISPLAY_NAME)

    def set_allow_local_settings(self, allow: bool, has_central: bool = False) -> None:
        self.a_cfg.setVisible(allow)
        self.a_sync.setVisible(has_central)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if sys.platform != "darwin" and reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.inspect_requested.emit()

    def show(self) -> None:
        self.tray.show()

    def notify(self, title: str, message: str) -> None:
        if self.tray.isVisible():
            self.tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 3500)
