"""Lớp phủ trong suốt click-through trên macOS, vẽ khung định vị chuẩn xác với chuyển động 60 FPS."""
from __future__ import annotations

import math
import sys

from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..capture.macutil import configure_hud_window
from .motion import DUR_OPEN_MS, FRAME_60FPS_MS, animations_enabled


def map_bbox_to_physical(
    bbox: tuple[int, int, int, int],
    target_rect: tuple[int, int, int, int],
    sent_size: tuple[int, int] | None = None,
    coord_mode: str = "auto",
) -> tuple[int, int, int, int]:
    """Ánh xạ bbox từ AI (0..1000 hoặc pixel ảnh đã gửi) về hệ tọa độ màn hình của ``target_rect``."""
    x1, y1, x2, y2 = bbox
    tw = max(1, target_rect[2] - target_rect[0])
    th = max(1, target_rect[3] - target_rect[1])

    use_abs = coord_mode == "absolute" or (
        coord_mode == "auto" and sent_size is not None and (x2 > 1000 or y2 > 1000)
    )
    if use_abs and sent_size and sent_size[0] > 0 and sent_size[1] > 0:
        sx, sy = tw / sent_size[0], th / sent_size[1]
        px1 = target_rect[0] + int(x1 * sx)
        py1 = target_rect[1] + int(y1 * sy)
        px2 = target_rect[0] + int(x2 * sx)
        py2 = target_rect[1] + int(y2 * sy)
    else:
        px1 = target_rect[0] + int(x1 / 1000.0 * tw)
        py1 = target_rect[1] + int(y1 / 1000.0 * th)
        px2 = target_rect[0] + int(x2 / 1000.0 * tw)
        py2 = target_rect[1] + int(y2 / 1000.0 * th)
    return px1, py1, max(px1 + 12, px2), max(py1 + 12, py2)


class HighlightOverlay(QWidget):
    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._box = QRectF()
        self._label = ""
        self._phase = 0.0
        self._enter_t = 1.0

        self._enter_anim = QVariantAnimation(self)
        self._enter_anim.setDuration(DUR_OPEN_MS)
        self._enter_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._enter_anim.valueChanged.connect(self._on_enter_val)

        self._pulse = QTimer(self)
        self._pulse.setInterval(FRAME_60FPS_MS)
        self._pulse.timeout.connect(self._tick)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.clear)

    def _on_enter_val(self, val) -> None:
        self._enter_t = float(val)
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.09) % (math.tau * 10)
        self.update()

    def show_physical_rect(self, phys_rect: tuple[int, int, int, int], label: str = "", seconds: int = 8) -> None:
        px1, py1, px2, py2 = phys_rect
        cx, cy = (px1 + px2) // 2, (py1 + py2) // 2
        scr = QGuiApplication.screenAt(QPointF(cx, cy).toPoint()) or QGuiApplication.primaryScreen()
        # Trên macOS, CGWindowBounds và QScreen.geometry đều đã dùng logical points (1x), không chia DPR lần nữa
        dpr = 1.0 if sys.platform == "darwin" else (scr.devicePixelRatio() if scr else 1.0)

        pad = 60
        gx = int(px1 / dpr) - pad
        gy = int(py1 / dpr) - pad
        gw = int((px2 - px1) / dpr) + pad * 2
        gh = int((py2 - py1) / dpr) + pad * 2

        self.setGeometry(QRect(gx, gy, max(120, gw), max(90, gh)))
        self._box = QRectF(pad, pad, max(16.0, (px2 - px1) / dpr), max(16.0, (py2 - py1) / dpr))
        self._label = (label or "Vị trí thao tác").strip()
        self._phase = 0.0

        self.show()
        configure_hud_window(self, exclude_from_capture=True, high_level=True)

        if animations_enabled():
            self._enter_t = 0.0
            self._enter_anim.stop()
            self._enter_anim.setStartValue(0.0)
            self._enter_anim.setEndValue(1.0)
            self._enter_anim.start()
            self._pulse.start()
        else:
            self._enter_t = 1.0
        self._hide_timer.start(max(2, seconds) * 1000)

    def clear(self) -> None:
        self._enter_anim.stop()
        self._pulse.stop()
        self._hide_timer.stop()
        self.hide()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._box.isEmpty():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setOpacity(max(0.05, self._enter_t))

        entry_spread = (1.0 - self._enter_t) * 8.0
        breath = 1.6 * (0.5 + 0.5 * math.sin(self._phase))
        grow = entry_spread + breath
        r = self._box.adjusted(-grow, -grow, grow, grow)

        halo_pen = QPen(QColor(59, 130, 246, 75), 5.0)
        p.setPen(halo_pen)
        p.setBrush(QColor(59, 130, 246, 22))
        p.drawRoundedRect(r, 7, 7)

        main_pen = QPen(QColor("#3B82F6"), 2.0)
        p.setPen(main_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 7, 7)

        if self._label:
            font = QFont(".AppleSystemUIFont" if sys.platform == "darwin" else "Segoe UI", 10, QFont.Weight.DemiBold)
            p.setFont(font)
            fm = p.fontMetrics()
            tw = min(310, fm.horizontalAdvance(self._label) + 20)
            th = fm.height() + 10
            ty = r.top() - th - 6
            if ty < 4:
                ty = r.bottom() + 6
            tag = QRectF(max(4.0, r.left()), ty, tw, th)
            path = QPainterPath()
            path.addRoundedRect(tag, 6, 6)
            p.fillPath(path, QColor(17, 17, 20, 242))
            p.setPen(QPen(QColor("#3B82F6"), 1.0))
            p.drawPath(path)
            p.setPen(QColor("#F4F4F5"))
            p.drawText(
                tag,
                Qt.AlignmentFlag.AlignCenter,
                fm.elidedText(self._label, Qt.TextElideMode.ElideRight, int(tw - 14)),
            )
