"""Theo dõi sự kiện chuyển ứng dụng trên macOS qua NSWorkspace notification (quyền user thường)."""
from __future__ import annotations

import logging
import os
import sys
from typing import Any, Callable

from . import macutil as m
from .ax import find_error_dialogs

log = logging.getLogger(__name__)


class MacWindowWatcher:
    """Đăng ký observer NSWorkspaceDidActivateApplicationNotification để phát hiện đổi cửa sổ tức thì."""

    def __init__(self, on_window_event: Callable[[int], None]) -> None:
        self._cb = on_window_event
        self._observer: Any = None

    def start(self) -> bool:
        if sys.platform != "darwin":
            return False
        if self._observer is not None:
            return True
        try:
            import AppKit  # type: ignore[import-not-found]

            nc = AppKit.NSWorkspace.sharedWorkspace().notificationCenter()

            def _on_activate(note: Any) -> None:
                try:
                    info = note.userInfo() or {}
                    app = info.get(AppKit.NSWorkspaceApplicationKey)
                    if app is not None and int(app.processIdentifier() or 0) == os.getpid():
                        return
                    wid = m.foreground_window()
                    if wid:
                        self._cb(wid)
                except Exception:
                    pass

            self._observer = nc.addObserverForName_object_queue_usingBlock_(
                AppKit.NSWorkspaceDidActivateApplicationNotification,
                None,
                None,
                _on_activate,
            )
            return self._observer is not None
        except Exception as e:
            log.debug("Không gắn được NSWorkspace observer, sẽ dùng QTimer định kỳ: %s", e)
            return False

    def stop(self) -> None:
        if self._observer is None or sys.platform != "darwin":
            return
        try:
            import AppKit  # type: ignore[import-not-found]

            nc = AppKit.NSWorkspace.sharedWorkspace().notificationCenter()
            nc.removeObserver_(self._observer)
        except Exception:
            pass
        self._observer = None


# Alias tương thích với kiến trúc controller
WinEventHook = MacWindowWatcher


def has_active_error_dialog(exclude_hwnds: set[int] | None = None) -> bool:
    try:
        return bool(find_error_dialogs(exclude=exclude_hwnds, max_windows=20))
    except Exception:
        return False
