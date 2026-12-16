"""Nút kích hoạt nổi trên macOS (Obsidian Squircle HUD) — không cướp focus, nổi trên mọi Space, 60 FPS."""
from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QAction, QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QMenu, QWidget

from ..capture.macutil import configure_hud_window
from .hotkey import format_hotkey_display
from .icons import draw_ai_helper_mark, make_app_icon
from .motion import DUR_HOVER_MS, DUR_SNAP_MS, FRAME_60FPS_MS, animations_enabled

__all__ = ["FloatingBubble", "MENU_QSS", "make_app_icon"]

MENU_QSS = """
QMenu {
    background-color: #141418;
    color: #F4F4F5;
    border: 1px solid #27272F;
    border-radius: 8px;
    padding: 5px;
    font-family: ".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue", "Segoe UI";
    font-size: 12.5px;
}
QMenu::item {
    padding: 6px 14px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: #23232B;
    color: #FFFFFF;
}
QMenu::separator {
    height: 1px;
    background: #23232A;
    margin: 4px 6px;
}
"""


class FloatingBubble(QWidget):
    clicked = Signal()
    quick_ask_requested = Signal()
    topic_requested = Signal(str)
    settings_requested = Signal()
    permissions_requested = Signal()
    about_requested = Signal()
    check_update_requested = Signal()
    apply_update_requested = Signal()
    sync_requested = Signal()
    quit_requested = Signal()

    def __init__(
        self,
        size: int = 46,
        allow_local_settings: bool = True,
        has_central: bool = False,
        hotkey_spec: str = "cmd+shift+space",
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self._size = max(40, size)
        self.setFixedSize(self._size + 12, self._size + 12)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self.capture_excluded = False
        self._allow_local_settings = allow_local_settings
        self._has_central = has_central
        self._hotkey_label = format_hotkey_display(hotkey_spec)
        self._has_error = False
        self._update_version: str = ""
        self._busy = False
        self._pressed = False
        self._hover_t = 0.0
        self._phase = 0.0

        self._drag_start_global: QPoint | None = None
        self._drag_origin_pos: QPoint | None = None
        self._dragged = False

        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(DUR_HOVER_MS)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_val)

        self._snap_anim = QPropertyAnimation(self, b"pos", self)
        self._snap_anim.setDuration(DUR_SNAP_MS)
        self._snap_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._anim = QTimer(self)
        self._anim.setInterval(FRAME_60FPS_MS)
        self._anim.timeout.connect(self._on_tick)

        self._update_tooltip()
        self.place_default()

    def set_hotkey_spec(self, spec: str) -> None:
        self._hotkey_label = format_hotkey_display(spec)
        self._update_tooltip()

    def set_allow_local_settings(self, allow: bool, has_central: bool = False) -> None:
        self._allow_local_settings = allow
        self._has_central = has_central

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.capture_excluded = configure_hud_window(self, exclude_from_capture=True, high_level=True)

    def place_default(self) -> None:
        scr = QGuiApplication.primaryScreen()
        if not scr:
            return
        geo = scr.availableGeometry()
        x = geo.right() - self.width() - 10
        y = geo.top() + int(geo.height() * 0.45)
        self.move(x, y)

    def set_error_alert(self, active: bool) -> None:
        if self._has_error == active:
            return
        self._has_error = active
        self._sync_timer()
        self._update_tooltip()
        self.update()

    def set_update_available(self, version: str | None) -> None:
        v = (version or "").strip()
        if self._update_version == v:
            return
        self._update_version = v
        self._update_tooltip()
        self.update()

    def set_busy(self, busy: bool) -> None:
        if self._busy == busy:
            return
        self._busy = busy
        self._sync_timer()
        self._update_tooltip()
        self.update()

    def _sync_timer(self) -> None:
        if (self._busy or self._has_error) and animations_enabled():
            if not self._anim.isActive():
                self._anim.start()
        else:
            self._anim.stop()

    def _on_tick(self) -> None:
        self._phase = (self._phase + 0.11) % (math.tau * 10)
        self.update()

    def _on_hover_val(self, val) -> None:
        self._hover_t = float(val)
        self.update()

    def _animate_hover(self, target: float) -> None:
        self._hover_anim.stop()
        if not animations_enabled():
            self._hover_t = target
            self.update()
            return
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(target)
        self._hover_anim.start()

    def _update_tooltip(self) -> None:
        if self._has_error:
            self.setToolTip("Phát hiện thông báo lỗi — Bấm để xem giải thích")
        elif self._busy:
            self.setToolTip("Đang phân tích ngữ cảnh màn hình...")
        elif self._update_version:
            self.setToolTip("Có phiên bản mới, cập nhật ngay")
        else:
            self.setToolTip(f"AI Screen Helper ({self._hotkey_label})")

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._animate_hover(1.0)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._pressed = False
        self._animate_hover(0.0)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            # Hỗ trợ Control + Click như chuột phải trên Trackpad Mac
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self._open_menu(event.globalPosition().toPoint())
                event.accept()
                return
            self._snap_anim.stop()
            self._pressed = True
            self._drag_start_global = event.globalPosition().toPoint()
            self._drag_origin_pos = self.pos()
            self._dragged = False
            self.update()
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self._open_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_start_global is not None and self._drag_origin_pos is not None:
            delta = event.globalPosition().toPoint() - self._drag_start_global
            if delta.manhattanLength() > 5:
                self._dragged = True
                self._pressed = False
                self.move(self._drag_origin_pos + delta)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._drag_start_global is not None:
            was_dragged = self._dragged
            self._pressed = False
            self._drag_start_global = None
            self._drag_origin_pos = None
            self._dragged = False
            self.update()
            if was_dragged:
                self._snap_to_edge()
            else:
                self.clicked.emit()

    def _snap_to_edge(self) -> None:
        scr = QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()
        if not scr:
            return
        geo = scr.availableGeometry()
        cx = self.geometry().center().x()
        nx = (geo.left() + 8) if (cx - geo.left()) < (geo.right() - cx) else (geo.right() - self.width() - 8)
        ny = min(max(self.y(), geo.top() + 12), geo.bottom() - self.height() - 12)
        target = QPoint(nx, ny)
        if not animations_enabled():
            self.move(target)
            return
        self._snap_anim.stop()
        self._snap_anim.setStartValue(self.pos())
        self._snap_anim.setEndValue(target)
        self._snap_anim.start()

    def _open_menu(self, global_pos: QPoint) -> None:
        menu = QMenu()
        menu.setStyleSheet(MENU_QSS)

        a_scan = QAction("Đọc màn hình hiện tại", menu)
        a_scan.triggered.connect(self.clicked.emit)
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
        if self._has_central:
            a_sync = QAction("Đồng bộ nguồn tập trung", menu)
            a_sync.triggered.connect(self.sync_requested.emit)
            menu.addAction(a_sync)

        if self._allow_local_settings:
            a_cfg = QAction("Cấu hình kết nối AI...", menu)
            a_cfg.triggered.connect(self.settings_requested.emit)
            menu.addAction(a_cfg)

        a_perm = QAction("Quyền truy cập macOS...", menu)
        a_perm.triggered.connect(self.permissions_requested.emit)
        menu.addAction(a_perm)

        if self._update_version:
            a_upd = QAction("Có phiên bản mới, cập nhật ngay", menu)
            a_upd.triggered.connect(self.apply_update_requested.emit)
        else:
            a_upd = QAction("Kiểm tra cập nhật...", menu)
            a_upd.triggered.connect(self.check_update_requested.emit)
        menu.addAction(a_upd)

        a_about = QAction("Giới thiệu...", menu)
        a_about.triggered.connect(self.about_requested.emit)
        menu.addAction(a_about)

        a_quit = QAction("Thoát", menu)
        a_quit.triggered.connect(self.quit_requested.emit)
        menu.addAction(a_quit)

        menu.exec(global_pos)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        pad = 6.0
        press_dy = 1.0 if self._pressed else 0.0
        scale_inset = 0.9 if self._pressed else 0.0
        r = QRectF(
            pad + scale_inset,
            pad + scale_inset + press_dy,
            self.width() - (pad + scale_inset) * 2,
            self.height() - (pad + scale_inset) * 2,
        )
        radius = 12.0

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 55))
        p.drawRoundedRect(r.adjusted(-1.5, 0.5, 1.5, 3.5), radius + 1.5, radius + 1.5)
        p.setBrush(QColor(0, 0, 0, 90))
        p.drawRoundedRect(r.translated(0, 1.5), radius, radius)

        bg_v = int(20 + 8 * self._hover_t)
        p.setBrush(QColor(bg_v, bg_v, bg_v + 4, 242))

        if self._has_error:
            pulse = 0.5 + 0.5 * math.sin(self._phase * 1.4)
            rim_color = QColor(239, 68, 68, int(150 + 95 * pulse))
        else:
            rim_v = int(46 + 38 * self._hover_t)
            rim_color = QColor(rim_v, rim_v, rim_v + 8, 240)

        p.setPen(QPen(rim_color, 1.2))
        p.drawRoundedRect(r, radius, radius)

        if self._busy:
            arc_pen = QPen(QColor("#3B82F6"), 1.9)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(arc_pen)
            deg = int((self._phase * 180.0 / math.pi) * 2.2) % 360
            p.drawArc(r.adjusted(2.5, 2.5, -2.5, -2.5), -deg * 16, 85 * 16)

        fg_v = int(218 + 37 * self._hover_t)
        glyph_hex = QColor(fg_v, fg_v, min(255, fg_v + 4)).name()
        inset = r.width() * 0.22
        draw_ai_helper_mark(
            p,
            r.adjusted(inset, inset, -inset, -inset),
            glyph_hex,
            stroke=1.7,
            fill_alpha=int(16 + 18 * self._hover_t),
        )

        if self._has_error:
            pulse = 0.5 + 0.5 * math.sin(self._phase * 1.4)
            cx, cy = r.right() - 2.0, r.top() + 2.0
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(239, 68, 68, int(45 + 75 * pulse)))
            p.drawEllipse(QRectF(cx - 7.5, cy - 7.5, 15.0, 15.0))
            p.setPen(QPen(QColor("#111114"), 1.6))
            p.setBrush(QColor("#EF4444"))
            p.drawEllipse(QRectF(cx - 4.5, cy - 4.5, 9.0, 9.0))
        elif self._update_version:
            cx, cy = r.right() - 2.0, r.top() + 2.0
            p.setPen(QPen(QColor("#111114"), 1.6))
            p.setBrush(QColor("#10B981"))
            p.drawEllipse(QRectF(cx - 4.3, cy - 4.3, 8.6, 8.6))
