"""Gom toàn bộ ngữ cảnh màn hình macOS tại một thời điểm. Ảnh chỉ nằm trên RAM."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import logging

from PIL import Image

from . import macutil as m
from . import screen
from .ax import WindowInfo, find_error_dialogs, window_info
from .clipboard import read_clipboard_text

log = logging.getLogger(__name__)


@dataclass
class Snapshot:
    window: WindowInfo | None
    error_dialogs: list[WindowInfo] = field(default_factory=list)
    target_img: Image.Image | None = None
    target_rect: tuple[int, int, int, int] | None = None
    target_sent_size: tuple[int, int] | None = None
    full_img: Image.Image | None = None
    clipboard: str | None = None
    timestamp: datetime = field(default_factory=datetime.now)

    @property
    def primary_error(self) -> WindowInfo | None:
        return self.error_dialogs[0] if self.error_dialogs else None

    @property
    def target_window(self) -> WindowInfo | None:
        return self.primary_error or self.window

    def image_data_urls(self, max_side: int, full_side: int, send_full: bool = True) -> list[str]:
        urls: list[str] = []
        if self.target_img is not None:
            img = screen.downscale(self.target_img, max_side)
            self.target_sent_size = img.size
            urls.append(screen.to_data_url(img, "PNG"))
        if send_full and self.full_img is not None:
            urls.append(screen.to_data_url(screen.downscale(self.full_img, full_side), "JPEG", 80))
        return urls

    def dispose(self) -> None:
        for attr in ("target_img", "full_img"):
            img = getattr(self, attr)
            if img is not None:
                try:
                    img.close()
                except Exception:
                    pass
                setattr(self, attr, None)


def _is_dialog_relevant_to_foreground(err: WindowInfo, fg_hwnd: int, fg_pid: int, z_order: dict[int, int]) -> bool:
    """Chỉ chọn hộp thoại lỗi liên quan tới cửa sổ người dùng đang nhìn (hoặc nổi che lên trên)."""
    if not fg_hwnd:
        return True
    if err.hwnd == fg_hwnd:
        return True
    if fg_pid and err.pid and err.pid == fg_pid:
        return True
    if err.process_name.lower() in m.SYSTEM_ALERT_OWNERS:
        return True
    fg_z = z_order.get(fg_hwnd)
    err_z = z_order.get(err.hwnd)
    if fg_z is not None and err_z is not None and err_z < fg_z:
        return True
    return False


def peek_active_context(
    foreground_hwnd: int | None = None,
    own_hwnds: set[int] | None = None,
    ax_timeout_s: float = 0.6,
    max_text_chars: int = 1800,
) -> Snapshot:
    """Quét nhanh siêu nhẹ (KHÔNG chụp ảnh, KHÔNG gọi server) để lấy ngữ cảnh cửa sổ cho phần gợi ý Home."""
    own = own_hwnds or set()
    fg = foreground_hwnd or m.foreground_window(exclude=own)
    if fg in own or (fg and m.is_shell_window(fg)):
        fg = 0
    if not fg or not m.is_real_visible_window(fg):
        fg = m.find_topmost_external_window(exclude=own)

    win = window_info(fg, deep=True, timeout_s=ax_timeout_s, max_chars=max_text_chars) if fg else None
    all_errors = find_error_dialogs(exclude=own)
    z_order = {wid: idx for idx, wid in enumerate(m.top_level_windows(exclude=own))}
    fg_pid = (win.pid if win else 0) or (m.window_pid(fg) if fg else 0)
    errors = [e for e in all_errors if _is_dialog_relevant_to_foreground(e, fg, fg_pid, z_order)]
    if win and win.error_score >= 3 and all(e.hwnd != win.hwnd for e in errors):
        errors.insert(0, win)

    return Snapshot(window=win, error_dialogs=errors, clipboard=read_clipboard_text(max_chars=600))


def take_snapshot(
    foreground_hwnd: int | None = None,
    own_hwnds: set[int] | None = None,
    ax_timeout_s: float = 1.2,
    max_text_chars: int = 3000,
    capture_full: bool = True,
) -> Snapshot:
    own = own_hwnds or set()
    fg = foreground_hwnd or m.foreground_window(exclude=own)
    if fg in own or (fg and m.is_shell_window(fg)):
        fg = 0
    if not fg or not m.is_real_visible_window(fg):
        fg = m.find_topmost_external_window(exclude=own)

    win = window_info(fg, deep=True, timeout_s=ax_timeout_s, max_chars=max_text_chars) if fg else None
    all_errors = find_error_dialogs(exclude=own)
    z_order = {wid: idx for idx, wid in enumerate(m.top_level_windows(exclude=own))}
    fg_pid = (win.pid if win else 0) or (m.window_pid(fg) if fg else 0)
    errors = [e for e in all_errors if _is_dialog_relevant_to_foreground(e, fg, fg_pid, z_order)]
    if win and win.error_score >= 3 and all(e.hwnd != win.hwnd for e in errors):
        errors.insert(0, win)

    snap = Snapshot(window=win, error_dialogs=errors, clipboard=read_clipboard_text())
    target = snap.target_window
    try:
        vs = screen.virtual_screen()
        if target and target.rect:
            rect = screen.clamp(target.rect, vs)
            if rect:
                snap.target_img = screen.grab(rect)
                snap.target_rect = rect
        if capture_full or snap.target_img is None:
            mon = screen.monitor_for_rect(target.rect if target else None)
            snap.full_img = screen.grab(mon)
            if snap.target_img is None:
                snap.target_img, snap.full_img = snap.full_img, None
                snap.target_rect = mon
    except Exception as e:
        log.warning("Chụp màn hình macOS lỗi: %s", e)
    return snap
