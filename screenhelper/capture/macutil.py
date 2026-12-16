"""Các hàm tiện ích cửa sổ & NSWindow trên macOS (Quartz / AppKit, quyền user thường)."""
from __future__ import annotations

import ctypes
import logging
import os
import sys
from typing import Any

log = logging.getLogger(__name__)

# Các tiến trình hệ thống/shell của macOS không được coi là cửa sổ làm việc của người dùng
SHELL_OWNERS = {
    "dock",
    "window server",
    "windowserver",
    "windowmanager",
    "control center",
    "controlcenter",
    "notification center",
    "notificationcenter",
    "spotlight",
    "systemuiserver",
    "wallpaper",
    "loginwindow",
    "screensaverengine",
    "TEXTINPUTMENUAGENT".lower(),
    "textinputswitcher",
}

# Các tiến trình hộp thoại hệ thống của macOS (Gatekeeper, Crash Reporter, Alert...)
SYSTEM_ALERT_OWNERS = {
    "coreservicesuiagent",
    "usernotificationcenter",
    "problem reporter",
    "securityagent",
    "universalaccessauthwarn",
}

# Hằng số AppKit / NSWindow
NSApplicationActivationPolicyRegular = 0
NSApplicationActivationPolicyAccessory = 1
NSFloatingWindowLevel = 3
NSStatusWindowLevel = 25
NSWindowSharingNone = 0
NSWindowSharingReadOnly = 1
NSWindowCollectionBehaviorCanJoinAllSpaces = 1 << 0
NSWindowCollectionBehaviorStationary = 1 << 4
NSWindowCollectionBehaviorIgnoresCycle = 1 << 6
NSWindowCollectionBehaviorFullScreenAuxiliary = 1 << 8


def is_shell_owner(owner_name: str, title: str = "") -> bool:
    low = (owner_name or "").strip().lower()
    if not low:
        return True
    if low in SHELL_OWNERS:
        return True
    # Finder desktop icon layer không có tiêu đề hoặc tiêu đề rỗng ở kích thước full màn hình được lọc qua layer,
    # còn cửa sổ Finder thật luôn có layer == 0.
    return False


def configure_accessory_app() -> None:
    """Chạy ứng dụng ở chế độ Accessory (LSUIElement — có icon Menu Bar, không chiếm chỗ trên Dock)."""
    if sys.platform != "darwin":
        return
    try:
        import AppKit  # type: ignore[import-not-found]

        ns_app = AppKit.NSApplication.sharedApplication()
        if ns_app is not None:
            ns_app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    except Exception as e:
        log.debug("Không đặt được NSApplicationActivationPolicyAccessory: %s", e)


def _nswindow_from_qwidget(widget: Any) -> Any | None:
    if sys.platform != "darwin" or widget is None:
        return None
    try:
        import objc  # type: ignore[import-not-found]

        wid = int(widget.winId())
        if not wid:
            return None
        ns_view = objc.objc_object(c_void_p=ctypes.c_void_p(wid))
        return ns_view.window() if ns_view is not None else None
    except Exception as e:
        log.debug("Không lấy được NSWindow từ QWidget: %s", e)
        return None


def get_cg_window_id(widget: Any) -> int:
    """Trả về CGWindowID (windowNumber) thực tế của một QWidget trên macOS."""
    ns_win = _nswindow_from_qwidget(widget)
    if ns_win is not None:
        try:
            num = int(ns_win.windowNumber())
            if num > 0:
                return num
        except Exception:
            pass
    try:
        return int(widget.winId()) if widget is not None else 0
    except Exception:
        return 0


def configure_hud_window(
    widget: Any,
    exclude_from_capture: bool = True,
    high_level: bool = False,
    hides_on_deactivate: bool = False,
) -> bool:
    """Cấu hình NSWindow cho Bubble / Panel / HighlightOverlay:
    - Nổi trên mọi cửa sổ ứng dụng (kể cả Space toàn màn hình).
    - Tự loại trừ khỏi ảnh chụp màn hình ở tầng WindowServer (NSWindowSharingNone).
    """
    ns_win = _nswindow_from_qwidget(widget)
    if ns_win is None:
        return False
    try:
        level = NSStatusWindowLevel if high_level else NSFloatingWindowLevel
        ns_win.setLevel_(level)
        behavior = (
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
            | NSWindowCollectionBehaviorIgnoresCycle
        )
        ns_win.setCollectionBehavior_(behavior)
        ns_win.setHidesOnDeactivate_(bool(hides_on_deactivate))
        if exclude_from_capture:
            ns_win.setSharingType_(NSWindowSharingNone)
        return True
    except Exception as e:
        log.debug("Cấu hình NSWindow lỗi: %s", e)
        return False


def exclude_from_capture(widget_or_wid: Any) -> bool:
    if sys.platform != "darwin":
        return False
    if hasattr(widget_or_wid, "winId"):
        return configure_hud_window(widget_or_wid, exclude_from_capture=True)
    return False


def frontmost_app_info() -> tuple[int, str, str]:
    """Trả về ``(pid, localized_name, bundle_id)`` của ứng dụng đang active phía trước."""
    if sys.platform != "darwin":
        return (0, "", "")
    try:
        import AppKit  # type: ignore[import-not-found]

        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None:
            return (0, "", "")
        pid = int(app.processIdentifier() or 0)
        name = str(app.localizedName() or "")
        bid = str(app.bundleIdentifier() or "")
        return (pid, name, bid)
    except Exception:
        return (0, "", "")


def list_onscreen_window_dicts(exclude_window_ids: set[int] | None = None) -> list[dict[str, Any]]:
    """Liệt kê các cửa sổ đang hiển thị theo thứ tự Z (trên cùng trước) qua Quartz CGWindowListCopyWindowInfo."""
    if sys.platform != "darwin":
        return []
    excl = exclude_window_ids or set()
    own_pid = os.getpid()
    out: list[dict[str, Any]] = []
    try:
        import Quartz  # type: ignore[import-not-found]

        opts = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        raw_list = Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []
        for item in raw_list:
            wid = int(item.get("kCGWindowNumber", 0) or 0)
            if not wid or wid in excl:
                continue
            pid = int(item.get("kCGWindowOwnerPID", 0) or 0)
            if pid == own_pid:
                continue
            layer = int(item.get("kCGWindowLayer", 0) or 0)
            # Layer 0 là cửa sổ ứng dụng thường; 1..20 có thể là modal alert/panel hệ thống; >=24 là Menu Bar/Status Bar
            if layer < 0 or layer >= 24:
                continue
            alpha = float(item.get("kCGWindowAlpha", 1.0) or 0.0)
            if alpha <= 0.05:
                continue
            owner = str(item.get("kCGWindowOwnerName", "") or "").strip()
            title = str(item.get("kCGWindowName", "") or "").strip()
            if is_shell_owner(owner, title):
                continue
            b = item.get("kCGWindowBounds") or {}
            x = int(round(float(b.get("X", 0) or 0)))
            y = int(round(float(b.get("Y", 0) or 0)))
            w = int(round(float(b.get("Width", 0) or 0)))
            h = int(round(float(b.get("Height", 0) or 0)))
            if w < 36 or h < 28:
                continue
            out.append(
                {
                    "hwnd": wid,
                    "pid": pid,
                    "owner": owner,
                    "title": title,
                    "layer": layer,
                    "rect": (x, y, x + w, y + h),
                }
            )
    except Exception as e:
        log.debug("CGWindowListCopyWindowInfo lỗi: %s", e)
    return out


def top_level_windows(exclude: set[int] | None = None) -> list[int]:
    return [d["hwnd"] for d in list_onscreen_window_dicts(exclude_window_ids=exclude)]


def window_meta(hwnd: int) -> dict[str, Any] | None:
    if not hwnd:
        return None
    for d in list_onscreen_window_dicts():
        if d["hwnd"] == hwnd:
            return d
    return None


def window_pid(hwnd: int) -> int:
    m = window_meta(hwnd)
    return int(m["pid"]) if m else 0


def window_process_name(hwnd: int) -> str:
    m = window_meta(hwnd)
    return str(m["owner"]) if m else ""


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    m = window_meta(hwnd)
    return m["rect"] if m else None


def is_real_visible_window(hwnd: int) -> bool:
    return window_meta(hwnd) is not None


def is_shell_window(hwnd: int) -> bool:
    m = window_meta(hwnd)
    if not m:
        return True
    return is_shell_owner(m["owner"], m["title"])


def root_window(hwnd: int) -> int:
    return hwnd


def foreground_window(exclude: set[int] | None = None) -> int:
    """Tìm CGWindowID của cửa sổ đang active phía trước (bỏ qua cửa sổ của chính AI Screen Helper)."""
    wins = list_onscreen_window_dicts(exclude_window_ids=exclude)
    if not wins:
        return 0
    # Nếu trên cùng là hộp thoại hệ thống (Gatekeeper, Crash Reporter...), ưu tiên ngay
    top = wins[0]
    if top["owner"].lower() in SYSTEM_ALERT_OWNERS:
        return int(top["hwnd"])
    fg_pid, _, _ = frontmost_app_info()
    if fg_pid and fg_pid != os.getpid():
        for w in wins:
            if w["pid"] == fg_pid:
                return int(w["hwnd"])
    return int(top["hwnd"])


def find_topmost_external_window(exclude: set[int] | None = None) -> int:
    return foreground_window(exclude=exclude)
