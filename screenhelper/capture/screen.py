"""Chụp màn hình trên macOS 14+ hoàn toàn trong RAM bằng ScreenCaptureKit (tự loại trừ cửa sổ của chính app).

Tuyệt đối KHÔNG bao giờ gọi ``screencapture <file>`` hay ghi tạm ảnh ra ổ đĩa.
"""
from __future__ import annotations

import base64
import io
import logging
import os
import sys
import threading
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

log = logging.getLogger(__name__)

Rect = tuple[int, int, int, int]  # (left, top, right, bottom) theo tọa độ điểm logic Quartz/Qt


def monitors() -> list[Rect]:
    """Danh sách khung tọa độ (points, gốc trên-trái) của các màn hình đang gắn."""
    if sys.platform == "darwin":
        try:
            import Quartz  # type: ignore[import-not-found]

            err, ids, cnt = Quartz.CGGetActiveDisplayList(16, None, None)
            if err == 0 and cnt:
                out: list[Rect] = []
                for did in ids[:cnt]:
                    b = Quartz.CGDisplayBounds(did)
                    x = int(round(b.origin.x))
                    y = int(round(b.origin.y))
                    w = int(round(b.size.width))
                    h = int(round(b.size.height))
                    if w > 0 and h > 0:
                        out.append((x, y, x + w, y + h))
                if out:
                    return out
        except Exception:
            pass

    try:
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.instance() is not None:
            rects: list[Rect] = []
            for s in QGuiApplication.screens():
                g = s.geometry()
                rects.append((g.left(), g.top(), g.left() + g.width(), g.top() + g.height()))
            if rects:
                return rects
    except Exception:
        pass
    return [(0, 0, 1440, 900)]


def virtual_screen() -> Rect:
    mons = monitors()
    l = min(m[0] for m in mons)
    t = min(m[1] for m in mons)
    r = max(m[2] for m in mons)
    b = max(m[3] for m in mons)
    return (l, t, r, b)


def monitor_for_rect(rect: Rect | None) -> Rect:
    mons = monitors()
    if not rect:
        return mons[0]
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    for m in mons:
        if m[0] <= cx < m[2] and m[1] <= cy < m[3]:
            return m
    return mons[0]


def clamp(rect: Rect, bounds: Rect) -> Rect | None:
    l, t = max(rect[0], bounds[0]), max(rect[1], bounds[1])
    r, b = min(rect[2], bounds[2]), min(rect[3], bounds[3])
    if r - l < 10 or b - t < 10:
        return None
    return (l, t, r, b)


def _cgimage_to_pil_in_ram(cg_image: Any) -> Image.Image | None:
    """Chuyển trực tiếp CGImageRef sang PIL.Image ngay trên RAM qua NSBitmapImageRep / CGDataProvider."""
    if cg_image is None:
        return None
    try:
        import AppKit  # type: ignore[import-not-found]

        rep = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(cg_image)
        if rep is not None:
            png_data = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
            if png_data is not None:
                raw = bytes(png_data)
                with io.BytesIO(raw) as bio:
                    return Image.open(bio).convert("RGB")
    except Exception as e:
        log.debug("NSBitmapImageRep chuyển CGImage lỗi, thử raw provider: %s", e)

    try:
        import Quartz  # type: ignore[import-not-found]

        width = int(Quartz.CGImageGetWidth(cg_image))
        height = int(Quartz.CGImageGetHeight(cg_image))
        bpr = int(Quartz.CGImageGetBytesPerRow(cg_image))
        provider = Quartz.CGImageGetDataProvider(cg_image)
        if width <= 0 or height <= 0 or provider is None:
            return None
        data = Quartz.CGDataProviderCopyData(provider)
        buf = bytes(data)
        return Image.frombuffer("RGBA", (width, height), buf, "raw", "BGRA", bpr, 1).convert("RGB")
    except Exception as e:
        log.debug("CGDataProviderCopyData lỗi: %s", e)
        return None


def _grab_screencapturekit(rect: Rect) -> Image.Image | None:
    """Chụp vùng ``rect`` trên macOS 14+ bằng ScreenCaptureKit (loại trừ tiến trình AI Screen Helper)."""
    if sys.platform != "darwin":
        return None
    try:
        import Quartz  # type: ignore[import-not-found]
        import ScreenCaptureKit as SCK  # type: ignore[import-not-found]
    except Exception as e:
        log.debug("ScreenCaptureKit chưa sẵn sàng: %s", e)
        return None

    content_box: dict[str, Any] = {}
    ev_content = threading.Event()

    def _on_content(content: Any, err: Any) -> None:
        content_box["content"] = content
        content_box["err"] = err
        ev_content.set()

    try:
        SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
            False, True, _on_content
        )
    except Exception as e:
        log.debug("Gọi getShareableContent lỗi: %s", e)
        return None

    if not ev_content.wait(2.5) or content_box.get("content") is None:
        return None

    content = content_box["content"]
    displays = list(content.displays() or [])
    if not displays:
        return None

    # Chọn SCDisplay chứa tâm của rect
    cx = (rect[0] + rect[2]) / 2.0
    cy = (rect[1] + rect[3]) / 2.0
    chosen_disp = displays[0]
    disp_bounds = Quartz.CGDisplayBounds(chosen_disp.displayID())
    for d in displays:
        b = Quartz.CGDisplayBounds(d.displayID())
        if b.origin.x <= cx < (b.origin.x + b.size.width) and b.origin.y <= cy < (b.origin.y + b.size.height):
            chosen_disp = d
            disp_bounds = b
            break

    # Giao rect với khung màn hình đã chọn và chuyển về tọa độ tương đối bên trong màn hình đó
    dx = float(disp_bounds.origin.x)
    dy = float(disp_bounds.origin.y)
    dw = float(disp_bounds.size.width)
    dh = float(disp_bounds.size.height)

    clamped = clamp(rect, (int(round(dx)), int(round(dy)), int(round(dx + dw)), int(round(dy + dh))))
    if not clamped:
        clamped = (int(round(dx)), int(round(dy)), int(round(dx + dw)), int(round(dy + dh)))

    rel_x = max(0.0, float(clamped[0]) - dx)
    rel_y = max(0.0, float(clamped[1]) - dy)
    rel_w = max(10.0, float(clamped[2] - clamped[0]))
    rel_h = max(10.0, float(clamped[3] - clamped[1]))

    # Tính hệ số Retina scale của màn hình để ảnh chụp nét @2x
    scale = 2.0
    try:
        mode = Quartz.CGDisplayCopyDisplayMode(chosen_disp.displayID())
        if mode is not None and Quartz.CGDisplayModeGetWidth(mode) > 0:
            scale = max(1.0, float(Quartz.CGDisplayModeGetPixelWidth(mode)) / float(Quartz.CGDisplayModeGetWidth(mode)))
    except Exception:
        scale = 2.0

    own_pid = os.getpid()
    own_apps = [a for a in (content.applications() or []) if int(a.processID()) == own_pid]
    flt = SCK.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(
        chosen_disp, own_apps, []
    )

    cfg = SCK.SCStreamConfiguration.alloc().init()
    cfg.setSourceRect_(Quartz.CGRectMake(rel_x, rel_y, rel_w, rel_h))
    cfg.setWidth_(max(16, int(round(rel_w * scale))))
    cfg.setHeight_(max(16, int(round(rel_h * scale))))
    cfg.setShowsCursor_(False)
    if hasattr(cfg, "setCapturesAudio_"):
        cfg.setCapturesAudio_(False)

    shot_box: dict[str, Any] = {}
    ev_shot = threading.Event()

    def _on_shot(cg_img: Any, err: Any) -> None:
        shot_box["img"] = cg_img
        shot_box["err"] = err
        ev_shot.set()

    try:
        SCK.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(flt, cfg, _on_shot)
    except Exception as e:
        log.debug("SCScreenshotManager.captureImage lỗi: %s", e)
        return None

    if not ev_shot.wait(3.0) or shot_box.get("img") is None:
        return None
    return _cgimage_to_pil_in_ram(shot_box["img"])


def grab(rect: Rect) -> Image.Image:
    """Chụp vùng ``rect`` hoàn toàn trên RAM, không ghi bất kỳ tệp nào ra đĩa."""
    img = _grab_screencapturekit(rect)
    if img is not None:
        return img

    if sys.platform == "darwin":
        try:
            import Quartz  # type: ignore[import-not-found]

            if hasattr(Quartz, "CGWindowListCreateImage"):
                cg_rect = Quartz.CGRectMake(rect[0], rect[1], max(10, rect[2] - rect[0]), max(10, rect[3] - rect[1]))
                cg_img = Quartz.CGWindowListCreateImage(
                    cg_rect,
                    Quartz.kCGWindowListOptionOnScreenOnly,
                    Quartz.kCGNullWindowID,
                    Quartz.kCGWindowImageDefault,
                )
                pil = _cgimage_to_pil_in_ram(cg_img)
                if pil is not None:
                    return pil
        except Exception:
            pass

    raise RuntimeError(
        "Chưa chụp được màn hình macOS (vui lòng cấp quyền Screen Recording cho AI Screen Helper trong System Settings > Privacy & Security)."
    )


def downscale(img: Image.Image, max_side: int) -> Image.Image:
    w, h = img.size
    scale = max_side / max(w, h)
    if scale >= 1:
        return img
    return img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)


def to_data_url(img: Image.Image, fmt: str = "PNG", quality: int = 85) -> str:
    buf = io.BytesIO()
    if fmt.upper() == "JPEG":
        img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
        mime = "image/jpeg"
    else:
        img.save(buf, format="PNG", optimize=True)
        mime = "image/png"
    data = base64.b64encode(buf.getvalue()).decode("ascii")
    buf.close()
    return f"data:{mime};base64,{data}"


def encode_image_bytes(raw_bytes: bytes, max_side: int = 1600, quality: int = 85) -> tuple[str, tuple[int, int]]:
    """Đọc ảnh người dùng gửi/dán từ bytes trong RAM, thu nhỏ và mã hóa JPEG data URL (không ghi đĩa)."""
    if not raw_bytes:
        raise ValueError("Dữ liệu ảnh trống.")
    with io.BytesIO(raw_bytes) as src:
        try:
            opened = Image.open(src)
        except UnidentifiedImageError as exc:
            raise ValueError("Không đọc được định dạng ảnh đính kèm.") from exc
        with opened:
            img = ImageOps.exif_transpose(opened)
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
            img = downscale(img, max_side)
            size = img.size
            url = to_data_url(img, fmt="JPEG", quality=quality)
    return url, size
