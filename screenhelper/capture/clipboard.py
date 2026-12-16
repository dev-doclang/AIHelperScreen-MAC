"""Đọc/ghi text trên Clipboard macOS qua NSPasteboard (fallback QGuiApplication.clipboard)."""
from __future__ import annotations

import sys


def read_clipboard_text(max_chars: int = 2000) -> str | None:
    if sys.platform == "darwin":
        try:
            import AppKit  # type: ignore[import-not-found]

            pb = AppKit.NSPasteboard.generalPasteboard()
            if pb is not None:
                raw = pb.stringForType_(AppKit.NSPasteboardTypeString)
                if raw:
                    txt = str(raw).strip()
                    return txt[:max_chars] if txt else None
                return None
        except Exception:
            pass

    try:
        from PySide6.QtCore import QCoreApplication, QThread
        from PySide6.QtGui import QGuiApplication

        app = QCoreApplication.instance()
        if app is not None and QThread.currentThread() == app.thread():
            cb = QGuiApplication.clipboard()
            if cb is not None:
                txt = (cb.text() or "").strip()
                return txt[:max_chars] if txt else None
    except Exception:
        pass
    return None


def write_clipboard_text(text: str) -> bool:
    if sys.platform == "darwin":
        try:
            import AppKit  # type: ignore[import-not-found]

            pb = AppKit.NSPasteboard.generalPasteboard()
            if pb is not None:
                pb.clearContents()
                ok = pb.setString_forType_(str(text or ""), AppKit.NSPasteboardTypeString)
                if ok:
                    return True
        except Exception:
            pass

    try:
        from PySide6.QtGui import QGuiApplication

        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(str(text or ""))
            return True
    except Exception:
        pass
    return False
