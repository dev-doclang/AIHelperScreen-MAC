"""Tiện ích kiểm tra cài đặt Reduced Motion của macOS Accessibility và thông số thời lượng chuẩn 60 FPS."""
from __future__ import annotations

import sys

DUR_OPEN_MS = 170
DUR_CLOSE_MS = 120
DUR_SNAP_MS = 180
DUR_HOVER_MS = 120
FRAME_60FPS_MS = 16


def animations_enabled() -> bool:
    """Trả False nếu người dùng bật Reduce Motion trong macOS System Settings > Accessibility > Display."""
    if sys.platform != "darwin":
        return True
    try:
        import AppKit  # type: ignore[import-not-found]

        ws = AppKit.NSWorkspace.sharedWorkspace()
        if ws is not None and hasattr(ws, "accessibilityDisplayShouldReduceMotion"):
            return not bool(ws.accessibilityDisplayShouldReduceMotion())
    except Exception:
        pass
    return True
