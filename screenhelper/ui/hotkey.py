"""Phím tắt toàn cục trên macOS (mặc định ``cmd+shift+space`` -> ``⌘⇧Space``).

Ưu tiên dùng Carbon ``RegisterEventHotKey`` (hoạt động ổn định trên macOS 14/15 Apple Silicon ngay cả trước khi cấp
Accessibility và tự nuốt phím để không phát tiếng bíp ở ứng dụng đang mở), kèm fallback ``NSEvent`` monitor.
"""
from __future__ import annotations

import ctypes
import logging
import sys
from typing import Any, Callable

log = logging.getLogger(__name__)

# Carbon modifier flags (Events.h)
CMD_KEY = 1 << 8       # 0x0100 (cmdKey)
SHIFT_KEY = 1 << 9     # 0x0200 (shiftKey)
OPTION_KEY = 1 << 11   # 0x0800 (optionKey)
CONTROL_KEY = 1 << 12  # 0x1000 (controlKey)

# Mã phím ảo ANSI macOS (kVK_*)
MAC_KEYCODES: dict[str, int] = {
    "a": 0x00,
    "s": 0x01,
    "d": 0x02,
    "f": 0x03,
    "h": 0x04,
    "g": 0x05,
    "z": 0x06,
    "x": 0x07,
    "c": 0x08,
    "v": 0x09,
    "b": 0x0B,
    "q": 0x0C,
    "w": 0x0D,
    "e": 0x0E,
    "r": 0x0F,
    "y": 0x10,
    "t": 0x11,
    "1": 0x12,
    "2": 0x13,
    "3": 0x14,
    "4": 0x15,
    "6": 0x16,
    "5": 0x17,
    "9": 0x19,
    "7": 0x1A,
    "8": 0x1C,
    "0": 0x1D,
    "o": 0x1F,
    "u": 0x20,
    "i": 0x22,
    "p": 0x23,
    "return": 0x24,
    "enter": 0x24,
    "l": 0x25,
    "j": 0x26,
    "k": 0x28,
    "n": 0x2D,
    "m": 0x2E,
    "tab": 0x30,
    "space": 0x31,
    "esc": 0x35,
    "escape": 0x35,
    "f1": 0x7A,
    "f2": 0x78,
    "f3": 0x63,
    "f4": 0x76,
    "f5": 0x60,
    "f6": 0x61,
    "f7": 0x62,
    "f8": 0x64,
    "f9": 0x65,
    "f10": 0x6D,
    "f11": 0x67,
    "f12": 0x6F,
}


def parse_hotkey(spec: str) -> tuple[int, int] | None:
    """Phân tích chuỗi phím tắt (vd ``cmd+shift+space``, ``ctrl+alt+space``) -> ``(carbon_mods, mac_keycode)``."""
    parts = [p.strip().lower() for p in (spec or "").split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    keycode: int | None = None
    for p in parts:
        if p in ("cmd", "command", "super", "win", "meta"):
            mods |= CMD_KEY
        elif p == "shift":
            mods |= SHIFT_KEY
        elif p in ("alt", "opt", "option"):
            mods |= OPTION_KEY
        elif p in ("ctrl", "control"):
            mods |= CONTROL_KEY
        elif p in MAC_KEYCODES:
            if keycode is not None:
                return None
            keycode = MAC_KEYCODES[p]
        else:
            return None
    if keycode is None or mods == 0:
        return None
    return (mods, keycode)


def format_hotkey_display(spec: str) -> str:
    """Hiển thị tổ hợp phím chuẩn ký hiệu Apple (vd ``cmd+shift+space`` -> ``⌘⇧Space``)."""
    parsed = parse_hotkey(spec)
    if not parsed:
        return (spec or "⌘⇧Space").upper()
    mods, keycode = parsed
    symbols: list[str] = []
    if mods & CONTROL_KEY:
        symbols.append("⌃")
    if mods & OPTION_KEY:
        symbols.append("⌥")
    if mods & CMD_KEY:
        symbols.append("⌘")
    if mods & SHIFT_KEY:
        symbols.append("⇧")
    key_name = next((k.capitalize() for k, v in MAC_KEYCODES.items() if v == keycode), "Space")
    if key_name.lower() in ("f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12"):
        key_name = key_name.upper()
    return "".join(symbols) + key_name


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


class _EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


_EventHandlerUPP = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


class GlobalHotkey:
    """Đăng ký phím tắt toàn cục trên macOS."""

    HOTKEY_SIG = 0x4153484D  # 'ASHM'
    HOTKEY_ID = 1

    def __init__(self, spec: str, callback: Callable[[], None]) -> None:
        self._spec = spec
        self._cb = callback
        self._carbon: Any = None
        self._hotkey_ref = ctypes.c_void_p(0)
        self._handler_ref = ctypes.c_void_p(0)
        self._c_handler: Any = None
        self._ns_global_mon: Any = None
        self._ns_local_mon: Any = None
        self._registered = False

    def register(self) -> bool:
        parsed = parse_hotkey(self._spec)
        if not parsed:
            log.warning("Cú pháp phím tắt không hợp lệ: %s", self._spec)
            return False
        if sys.platform != "darwin":
            return False

        mods, keycode = parsed
        if self._register_carbon(mods, keycode):
            self._registered = True
            return True
        if self._register_nsevent_fallback(mods, keycode):
            self._registered = True
            return True
        log.warning("Không đăng ký được phím tắt %s trên macOS", self._spec)
        return False

    def _register_carbon(self, mods: int, keycode: int) -> bool:
        try:
            from PySide6.QtCore import QTimer

            carbon = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Carbon.framework/Carbon")
            carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
            carbon.InstallEventHandler.argtypes = [
                ctypes.c_void_p,
                _EventHandlerUPP,
                ctypes.c_uint32,
                ctypes.POINTER(_EventTypeSpec),
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            carbon.InstallEventHandler.restype = ctypes.c_int32
            carbon.RegisterEventHotKey.argtypes = [
                ctypes.c_uint32,
                ctypes.c_uint32,
                _EventHotKeyID,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            carbon.RegisterEventHotKey.restype = ctypes.c_int32
            carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
            carbon.RemoveEventHandler.argtypes = [ctypes.c_void_p]

            target = carbon.GetApplicationEventTarget()
            if not target:
                return False

            kEventClassKeyboard = 0x6B657962  # 'keyb'
            kEventHotKeyPressed = 5

            def _on_hotkey(_next_handler: Any, _event: Any, _user_data: Any) -> int:
                QTimer.singleShot(0, self._cb)
                return 0

            self._c_handler = _EventHandlerUPP(_on_hotkey)
            ev_spec = _EventTypeSpec(kEventClassKeyboard, kEventHotKeyPressed)
            handler_ref = ctypes.c_void_p(0)
            st1 = carbon.InstallEventHandler(target, self._c_handler, 1, ctypes.byref(ev_spec), None, ctypes.byref(handler_ref))
            if st1 != 0:
                return False

            hk_id = _EventHotKeyID(self.HOTKEY_SIG, self.HOTKEY_ID)
            hk_ref = ctypes.c_void_p(0)
            st2 = carbon.RegisterEventHotKey(keycode, mods, hk_id, target, 0, ctypes.byref(hk_ref))
            if st2 != 0:
                if handler_ref.value:
                    carbon.RemoveEventHandler(handler_ref)
                return False

            self._carbon = carbon
            self._handler_ref = handler_ref
            self._hotkey_ref = hk_ref
            return True
        except Exception as e:
            log.debug("Carbon RegisterEventHotKey lỗi: %s", e)
            return False

    def _register_nsevent_fallback(self, mods: int, keycode: int) -> bool:
        try:
            import AppKit  # type: ignore[import-not-found]
            from PySide6.QtCore import QTimer

            ns_mask = 0
            if mods & CMD_KEY:
                ns_mask |= AppKit.NSEventModifierFlagCommand
            if mods & SHIFT_KEY:
                ns_mask |= AppKit.NSEventModifierFlagShift
            if mods & OPTION_KEY:
                ns_mask |= AppKit.NSEventModifierFlagOption
            if mods & CONTROL_KEY:
                ns_mask |= AppKit.NSEventModifierFlagControl
            relevant = (
                AppKit.NSEventModifierFlagCommand
                | AppKit.NSEventModifierFlagShift
                | AppKit.NSEventModifierFlagOption
                | AppKit.NSEventModifierFlagControl
            )

            def _matches(ev: Any) -> bool:
                try:
                    return int(ev.keyCode()) == keycode and (int(ev.modifierFlags()) & relevant) == ns_mask
                except Exception:
                    return False

            def _global_handler(ev: Any) -> None:
                if _matches(ev):
                    QTimer.singleShot(0, self._cb)

            def _local_handler(ev: Any) -> Any:
                if _matches(ev):
                    QTimer.singleShot(0, self._cb)
                    return None
                return ev

            self._ns_global_mon = AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
                AppKit.NSEventMaskKeyDown, _global_handler
            )
            self._ns_local_mon = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
                AppKit.NSEventMaskKeyDown, _local_handler
            )
            return self._ns_global_mon is not None or self._ns_local_mon is not None
        except Exception as e:
            log.debug("NSEvent hotkey fallback lỗi: %s", e)
            return False

    def unregister(self) -> None:
        if not self._registered:
            return
        try:
            if self._carbon is not None:
                if self._hotkey_ref.value:
                    self._carbon.UnregisterEventHotKey(self._hotkey_ref)
                    self._hotkey_ref = ctypes.c_void_p(0)
                if self._handler_ref.value:
                    self._carbon.RemoveEventHandler(self._handler_ref)
                    self._handler_ref = ctypes.c_void_p(0)
        except Exception:
            pass

        if sys.platform == "darwin" and (self._ns_global_mon or self._ns_local_mon):
            try:
                import AppKit  # type: ignore[import-not-found]

                if self._ns_global_mon:
                    AppKit.NSEvent.removeMonitor_(self._ns_global_mon)
                if self._ns_local_mon:
                    AppKit.NSEvent.removeMonitor_(self._ns_local_mon)
            except Exception:
                pass
        self._ns_global_mon = None
        self._ns_local_mon = None
        self._registered = False
