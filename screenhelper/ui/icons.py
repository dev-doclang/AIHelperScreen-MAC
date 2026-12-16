"""Hệ icon vector đồng nhất (nét 1.6px, bo đầu tròn, render @2x Retina HiDPI) — 0% emoji."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _make_canvas(logical_size: int, dpr: float = 2.0) -> tuple[QPixmap, QPainter]:
    px = int(logical_size * dpr)
    pix = QPixmap(px, px)
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return pix, p


def _stroke_pen(color: str, width: float = 1.6) -> QPen:
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _star4_path(cx: float, cy: float, radius: float, waist: float = 0.21) -> QPainterPath:
    c = radius * waist
    path = QPainterPath()
    path.moveTo(cx, cy - radius)
    path.quadTo(cx + c, cy - c, cx + radius, cy)
    path.quadTo(cx + c, cy + c, cx, cy + radius)
    path.quadTo(cx - c, cy + c, cx - radius, cy)
    path.quadTo(cx - c, cy - c, cx, cy - radius)
    path.closeSubpath()
    return path


def draw_ai_helper_mark(p: QPainter, rect: QRectF, color: str, stroke: float = 1.7, fill_alpha: int = 18) -> None:
    p.save()
    w, h = rect.width(), rect.height()
    l, t, _r, b = rect.left(), rect.top(), rect.right(), rect.bottom()

    body_bottom = b - h * 0.14
    rad = min(w, h) * 0.24
    body = QPainterPath()
    body.addRoundedRect(QRectF(l, t, w, body_bottom - t), rad, rad)

    tail = QPainterPath()
    tail.moveTo(l + w * 0.17, body_bottom - 1.0)
    tail.lineTo(l + w * 0.08, b)
    tail.lineTo(l + w * 0.38, body_bottom - 1.0)
    tail.closeSubpath()

    bubble = body.united(tail)
    base_col = QColor(color)
    if fill_alpha > 0:
        fill_col = QColor(base_col.red(), base_col.green(), base_col.blue(), fill_alpha)
        p.fillPath(bubble, fill_col)
    p.setPen(_stroke_pen(color, stroke))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(bubble)

    body_cy = (t + body_bottom) * 0.5
    star_main = _star4_path(l + w * 0.45, body_cy + h * 0.01, min(w, h) * 0.225, waist=0.20)
    star_sub = _star4_path(l + w * 0.72, t + (body_bottom - t) * 0.31, min(w, h) * 0.085, waist=0.24)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(base_col)
    p.drawPath(star_main)
    p.drawPath(star_sub)
    p.restore()


def draw_reticle(p: QPainter, rect: QRectF, color: str, stroke: float = 1.7) -> None:
    p.save()
    p.setPen(_stroke_pen(color, stroke))
    p.setBrush(Qt.BrushStyle.NoBrush)

    l, t, r, b = rect.left(), rect.top(), rect.right(), rect.bottom()
    arm = rect.width() * 0.27

    for (cx, cy, dx, dy) in [
        (l, t, arm, arm),
        (r, t, -arm, arm),
        (l, b, arm, -arm),
        (r, b, -arm, -arm),
    ]:
        path = QPainterPath()
        path.moveTo(cx, cy + dy)
        path.lineTo(cx, cy)
        path.lineTo(cx + dx, cy)
        p.drawPath(path)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    c = rect.center()
    p.drawEllipse(c, stroke * 1.05, stroke * 1.05)
    p.restore()


def icon_glyph(kind: str, color: str = "#E4E4E7", size: int = 16) -> QIcon:
    pix, p = _make_canvas(size)
    p.setPen(_stroke_pen(color, 1.55))
    p.setBrush(Qt.BrushStyle.NoBrush)
    m = 2.6
    s = float(size)
    r = QRectF(m, m, s - m * 2, s - m * 2)

    if kind == "scan":
        draw_reticle(p, r, color, 1.5)
    elif kind == "close":
        p.drawLine(QPointF(m + 1.2, m + 1.2), QPointF(s - m - 1.2, s - m - 1.2))
        p.drawLine(QPointF(s - m - 1.2, m + 1.2), QPointF(m + 1.2, s - m - 1.2))
    elif kind == "refresh":
        p.drawArc(r.adjusted(0.5, 0.5, -0.5, -0.5), 35 * 16, 285 * 16)
        tip = QPointF(r.right() - 0.5, r.top() + 3.2)
        path = QPainterPath()
        path.moveTo(tip.x() - 3.2, tip.y() - 0.4)
        path.lineTo(tip.x(), tip.y())
        path.lineTo(tip.x() + 0.3, tip.y() - 3.2)
        p.drawPath(path)
    elif kind == "send":
        cx = s / 2.0
        p.drawLine(QPointF(cx, s - m - 0.5), QPointF(cx, m + 0.8))
        path = QPainterPath()
        path.moveTo(cx - 3.6, m + 4.4)
        path.lineTo(cx, m + 0.8)
        path.lineTo(cx + 3.6, m + 4.4)
        p.drawPath(path)
    elif kind == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        sq = QRectF(s * 0.28, s * 0.28, s * 0.44, s * 0.44)
        p.drawRoundedRect(sq, 2.0, 2.0)
    elif kind == "external":
        p.drawLine(QPointF(m + 1.0, s - m - 1.0), QPointF(s - m - 1.0, m + 1.0))
        path = QPainterPath()
        path.moveTo(s - m - 5.2, m + 1.0)
        path.lineTo(s - m - 1.0, m + 1.0)
        path.lineTo(s - m - 1.0, m + 5.2)
        p.drawPath(path)
    elif kind == "target":
        c = r.center()
        p.drawEllipse(c, r.width() * 0.36, r.height() * 0.36)
        p.drawLine(QPointF(c.x(), m), QPointF(c.x(), m + 2.4))
        p.drawLine(QPointF(c.x(), s - m - 2.4), QPointF(c.x(), s - m))
        p.drawLine(QPointF(m, c.y()), QPointF(m + 2.4, c.y()))
        p.drawLine(QPointF(s - m - 2.4, c.y()), QPointF(s - m, c.y()))
    elif kind == "ticket":
        doc = QRectF(m + 1.0, m + 0.4, s - m * 2 - 2.0, s - m * 2 - 0.8)
        p.drawRoundedRect(doc, 2.2, 2.2)
        p.drawLine(QPointF(doc.left() + 2.6, doc.top() + 3.8), QPointF(doc.right() - 2.6, doc.top() + 3.8))
        p.drawLine(QPointF(doc.left() + 2.6, doc.top() + 7.0), QPointF(doc.right() - 4.2, doc.top() + 7.0))
    elif kind == "check":
        path = QPainterPath()
        path.moveTo(m + 0.8, s * 0.53)
        path.lineTo(s * 0.43, s - m - 1.4)
        path.lineTo(s - m - 0.6, m + 1.6)
        p.drawPath(path)
    elif kind == "chevron_left":
        path = QPainterPath()
        path.moveTo(s * 0.60, m + 1.4)
        path.lineTo(s * 0.35, s * 0.50)
        path.lineTo(s * 0.60, s - m - 1.4)
        p.drawPath(path)
    elif kind == "chevron_right":
        path = QPainterPath()
        path.moveTo(s * 0.40, m + 1.4)
        path.lineTo(s * 0.65, s * 0.50)
        path.lineTo(s * 0.40, s - m - 1.4)
        p.drawPath(path)
    elif kind == "alert":
        tri = QPainterPath()
        cx = s * 0.5
        tri.moveTo(cx, m + 0.6)
        tri.lineTo(s - m + 0.2, s - m - 0.6)
        tri.lineTo(m - 0.2, s - m - 0.6)
        tri.closeSubpath()
        p.drawPath(tri)
        p.drawLine(QPointF(cx, m + 4.4), QPointF(cx, s - m - 4.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(cx, s - m - 2.3), 0.95, 0.95)
    elif kind == "sparkle":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawPath(_star4_path(s * 0.48, s * 0.52, s * 0.30, waist=0.20))
        p.drawPath(_star4_path(s * 0.77, s * 0.25, s * 0.11, waist=0.25))
    elif kind == "image":
        frame = QRectF(m, m + 1.0, s - m * 2, s - m * 2 - 2.0)
        p.drawRoundedRect(frame, 2.2, 2.2)
        p.drawEllipse(QPointF(frame.left() + 3.4, frame.top() + 3.0), 1.0, 1.0)
        poly = QPainterPath()
        poly.moveTo(frame.left() + 1.0, frame.bottom() - 1.6)
        poly.lineTo(frame.left() + frame.width() * 0.40, frame.top() + frame.height() * 0.48)
        poly.lineTo(frame.left() + frame.width() * 0.65, frame.top() + frame.height() * 0.72)
        poly.lineTo(frame.left() + frame.width() * 0.80, frame.top() + frame.height() * 0.56)
        poly.lineTo(frame.right() - 1.0, frame.bottom() - 1.6)
        p.drawPath(poly)
    elif kind == "download":
        cx = s / 2.0
        p.drawLine(QPointF(cx, m + 0.6), QPointF(cx, s - m - 3.6))
        arr = QPainterPath()
        arr.moveTo(cx - 3.3, s - m - 6.6)
        arr.lineTo(cx, s - m - 3.2)
        arr.lineTo(cx + 3.3, s - m - 6.6)
        p.drawPath(arr)
        tray_p = QPainterPath()
        tray_p.moveTo(m + 0.6, s - m - 2.2)
        tray_p.lineTo(m + 0.6, s - m - 0.6)
        tray_p.lineTo(s - m - 0.6, s - m - 0.6)
        tray_p.lineTo(s - m - 0.6, s - m - 2.2)
        p.drawPath(tray_p)
    elif kind == "shield":
        cx = s / 2.0
        sh = QPainterPath()
        sh.moveTo(cx, m + 0.4)
        sh.lineTo(s - m - 0.6, m + 2.4)
        sh.lineTo(s - m - 1.0, s * 0.56)
        sh.quadTo(s - m - 1.4, s - m - 1.6, cx, s - m - 0.2)
        sh.quadTo(m + 1.4, s - m - 1.6, m + 1.0, s * 0.56)
        sh.lineTo(m + 0.6, m + 2.4)
        sh.closeSubpath()
        p.drawPath(sh)

    p.end()
    return QIcon(pix)


def make_app_icon(size: int = 64) -> QIcon:
    """Icon ứng dụng Obsidian squircle + biểu tượng Trợ lý AI."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    pad = size * 0.06
    body = QRectF(pad, pad, size - pad * 2, size - pad * 2)
    radius = size * 0.24
    p.setBrush(QColor("#141418"))
    p.setPen(QPen(QColor("#3F3F46"), max(1.2, size * 0.03)))
    p.drawRoundedRect(body, radius, radius)

    inner = body.adjusted(size * 0.19, size * 0.19, -size * 0.19, -size * 0.19)
    draw_ai_helper_mark(p, inner, "#FAFAFA", max(1.7, size * 0.048), fill_alpha=24)
    p.end()
    return QIcon(pix)


def make_menubar_icon(size: int = 18) -> QIcon:
    """Icon monochrome dạng template cho thanh Menu Bar macOS (tự đảo trắng/đen theo Light/Dark Mode)."""
    pix, p = _make_canvas(size, dpr=2.0)
    inner = QRectF(2.0, 2.0, size - 4.0, size - 4.0)
    draw_ai_helper_mark(p, inner, "#000000", stroke=1.55, fill_alpha=0)
    p.end()
    ic = QIcon(pix)
    ic.setIsMask(True)
    return ic
