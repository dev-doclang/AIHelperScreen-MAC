"""Bộ điều phối chính của AI Screen Helper trên macOS (Apple Silicon, macOS 14+).

Luồng tối ưu:
1. Bấm nút nổi / ⌘⇧Space → MỞ NGAY HUD (< 10ms) ở trang Gợi ý theo màn hình, KHÔNG tự gửi ảnh nặng lên server.
   - Hiện nút ĐỎ **Kiểm tra lỗi nhanh** (bấm vào mới chụp tươi màn hình RAM qua ScreenCaptureKit và gửi AI).
   - Hiện 3 tin nhắn mẫu gợi ý từ text Accessibility của cửa sổ đang mở + tinh chỉnh ngầm bằng model nhanh (text-only).
2. Theo dõi đổi cửa sổ trực tiếp qua NSWorkspace + timer 600ms để cập nhật ngữ cảnh và chống lẫn lịch sử cũ.
3. Kiểm tra quyền TCC (Screen Recording & Accessibility) và hiển thị dải nhắc cấp quyền ngay trên HUD nếu còn thiếu.
"""
from __future__ import annotations

import json
import logging
import sys
import threading
import time
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from .brain.intent import detect_intent
from .brain.knowledge import KnowledgeBase, load_playbook
from .brain.prompts import build_messages, split_response_meta
from .brain.suggestions import (
    QUICK_ERROR_PROMPT,
    SuggestionItem,
    build_ai_suggest_messages,
    build_local_suggestions,
    context_signature,
    parse_ai_suggestions,
)
from .brain.ticket import (
    DEFAULT_IT_EMAIL,
    build_it_ticket,
    build_it_ticket_subject,
    open_outlook_draft,
)
from .capture.clipboard import write_clipboard_text
from .capture.macutil import (
    find_topmost_external_window,
    foreground_window,
    get_cg_window_id,
    is_real_visible_window,
    is_shell_window,
    root_window,
    window_meta,
)
from .capture.permissions import check_permissions
from .capture.screen import encode_image_bytes
from .capture.snapshot import Snapshot, peek_active_context, take_snapshot
from .capture.watcher import WinEventHook, has_active_error_dialog
from .central import sync_central
from .config import APP_DISPLAY_NAME, APP_VERSION, Config, load_company_profile, load_config
from .env.discovery import EnvProfile, discover, get_cached_env
from .llm.client import LLMClient, LLMError
from .tools.registry import (
    OPEN_SETTINGS_TOOL,
    execute_tool,
    open_whitelisted_target,
    prefetch_diagnostics,
    tools_for_turn,
)
from .tools.settings_catalog import OpenIntent, detect_open_intent, normalize_settings_target
from .ui.about_dialog import AboutDialog
from .ui.bubble import FloatingBubble, make_app_icon
from .ui.highlight_overlay import HighlightOverlay, map_bbox_to_physical
from .ui.hotkey import GlobalHotkey
from .ui.panel import AssistantPanel, TicketDialog
from .ui.permissions_dialog import PermissionsDialog
from .ui.settings_dialog import SettingsDialog, SettingsPasswordDialog
from .ui.tray import TrayController
from .updater import (
    UpdateInfo,
    cleanup_applied_updates,
    fetch_update_info,
    has_update_source,
    launch_update_and_prepare_restart,
    stage_update,
)

log = logging.getLogger(__name__)

TOPIC_PROMPTS: dict[str, str] = {
    "printer": "Máy Mac tôi đang cần hỗ trợ về máy in (kiểm tra trạng thái máy in CUPS, lỗi in ấn hoặc cách kết nối máy in).",
    "vpn": "Hãy kiểm tra trạng thái VPN trên máy Mac của tôi và hướng dẫn cách kết nối nếu đang tắt.",
    "office": "Hãy kiểm tra trạng thái bản quyền Word / Office for Mac trên máy của tôi và hướng dẫn cách kích hoạt hợp lệ.",
    "network": "Hãy kiểm tra kết nối mạng Wi-Fi/LAN và Internet trên máy Mac của tôi xem đang gặp vấn đề ở đâu.",
}


class ScreenHelperController(QObject):
    _sig_context = Signal(int, str, bool)
    _sig_status = Signal(int, str)
    _sig_token = Signal(int, str)
    _sig_reset_stream = Signal(int)
    _sig_done = Signal(int, str, str)
    _sig_error_dot = Signal(bool)
    _sig_sync_done = Signal(bool, str, bool)
    _sig_peek_ready = Signal(int, object, bool)
    _sig_open_target = Signal(int, str)
    _sig_ai_suggest_ready = Signal(int, object, list)
    _sig_ticket_result = Signal(str, str, str)
    _sig_update_checked = Signal(object, bool, str)
    _sig_update_progress = Signal(int)
    _sig_update_ready_run = Signal(object, str)

    def __init__(self, app: QApplication, force_admin_config: bool = False) -> None:
        super().__init__()
        self.qapp = app
        self._force_admin_config = force_admin_config
        self.cfg: Config = load_config()
        self.company_profile: dict = load_company_profile()
        self.kb = KnowledgeBase()
        self.llm = self._build_llm()
        self.fast_llm = self._build_fast_llm()

        self._last_external_hwnd: int = 0
        self._last_external_key: tuple[int, str] = (0, "")
        self._live_peek: Snapshot | None = None
        self._live_sig: tuple[int, str, str, str] = (0, "", "", "")
        self._last_snapshot_meta: Snapshot | None = None
        self._last_snap_key: tuple[int, str] = (0, "")
        self._last_question: str = ""
        self._last_answer: str = ""
        self._last_diag_log: str = ""
        self._history: list[dict[str, str]] = []
        self._cancel_ev: threading.Event | None = None
        self._turn_id: int = 0
        self._suggest_id: int = 0
        self._suggest_cache: dict[tuple[int, str, str, str], list[SuggestionItem]] = {}
        self._check_running = False
        self._pending_update: UpdateInfo | None = None
        self._notified_update_ver: str = ""
        self._update_busy = False
        self._update_dismissed_ver: str = ""

        icon = make_app_icon(64)
        self.qapp.setWindowIcon(icon)

        allow_cfg = self._allow_settings()
        has_central = bool(self.cfg.get("central.sources", []))
        hotkey_spec = str(self.cfg.get("ui.hotkey", "cmd+shift+space"))
        self.bubble = FloatingBubble(
            size=int(self.cfg.get("ui.bubble_size", 46)),
            allow_local_settings=allow_cfg,
            has_central=has_central,
            hotkey_spec=hotkey_spec,
        )
        self.panel = AssistantPanel(
            width=int(self.cfg.get("ui.panel_width", 416)),
            height=int(self.cfg.get("ui.panel_height", 548)),
        )
        self.highlight = HighlightOverlay()
        self.tray = TrayController(icon, allow_local_settings=allow_cfg, has_central=has_central)
        self.hotkey: GlobalHotkey | None = None

        self._wire_signals()
        self._setup_hotkey()

        self._debounce_err = QTimer(self)
        self._debounce_err.setSingleShot(True)
        self._debounce_err.setInterval(320)
        self._debounce_err.timeout.connect(self._check_error_dialogs_async)

        self._fg_watch_timer = QTimer(self)
        self._fg_watch_timer.setInterval(600)
        self._fg_watch_timer.timeout.connect(self._poll_active_window)
        self._fg_watch_timer.start()

        self._win_hook = WinEventHook(self._on_win_event)
        if self.cfg.get("ui.watch_errors", True):
            if not self._win_hook.start():
                self._poll_timer = QTimer(self)
                self._poll_timer.setInterval(2500)
                self._poll_timer.timeout.connect(self._check_error_dialogs_async)
                self._poll_timer.start()

        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(max(5, int(self.cfg.get("central.refresh_minutes", 15))) * 60_000)
        self._sync_timer.timeout.connect(lambda: self._sync_central_async(notify=False))
        self._sync_timer.start()

        self._update_timer = QTimer(self)
        self._update_timer.timeout.connect(lambda: self.check_updates_async(manual=False))
        self._configure_update_timer()

        threading.Thread(target=self._warmup_background, daemon=True).start()

    def _allow_settings(self) -> bool:
        return self._force_admin_config or bool(self.cfg.get("ui.allow_local_settings", True))

    def _build_llm(self) -> LLMClient:
        l = self.cfg.llm
        return LLMClient(
            base_url=str(l.get("base_url", "http://localhost:8000/v1")),
            api_key=str(l.get("api_key", "")),
            model=str(l.get("model", "qwen3.5-9b")),
            timeout_s=float(l.get("timeout_s", 90)),
            temperature=float(l.get("temperature", 0.15)),
            max_tokens=int(l.get("max_tokens", 1500)),
            tools_mode=str(l.get("tools_mode", "auto")),
            max_tool_rounds=int(l.get("max_tool_rounds", 4)),
            max_concurrent=1,
            verify_tls=bool(l.get("verify_tls", True)),
            extra_body=l.get("extra_body") or {},
        )

    def _build_fast_llm(self) -> LLMClient:
        fp = self.cfg.fast_llm_params()
        return LLMClient(
            base_url=fp["base_url"],
            api_key=fp["api_key"],
            model=fp["model"],
            timeout_s=fp["timeout_s"],
            temperature=fp["temperature"],
            max_tokens=fp["max_tokens"],
            tools_mode="prefetch",
            max_tool_rounds=0,
            max_concurrent=1,
            verify_tls=fp["verify_tls"],
            extra_body=fp["extra_body"],
        )

    def _own_hwnds(self) -> set[int]:
        out: set[int] = set()
        for w in (self.bubble, self.panel, self.highlight):
            wid = get_cg_window_id(w)
            if wid:
                out.add(wid)
        return out

    def _wire_signals(self) -> None:
        self._sig_context.connect(self._on_turn_context)
        self._sig_status.connect(self._on_turn_status)
        self._sig_token.connect(self._on_turn_token)
        self._sig_reset_stream.connect(self._on_turn_reset_stream)
        self._sig_done.connect(self._on_turn_finished)
        self._sig_error_dot.connect(self.bubble.set_error_alert)
        self._sig_sync_done.connect(self._on_sync_finished)
        self._sig_peek_ready.connect(self._on_peek_ready)
        self._sig_open_target.connect(self._on_open_target)
        self._sig_ai_suggest_ready.connect(self._on_ai_suggest_ready)
        self._sig_ticket_result.connect(self._on_ticket_result)
        self._sig_update_checked.connect(self._on_update_checked)
        self._sig_update_progress.connect(self.panel.set_update_download_progress)
        self._sig_update_ready_run.connect(self._on_update_ready_run)

        self.bubble.clicked.connect(self.open_launcher)
        self.bubble.quick_ask_requested.connect(self.open_quick_ask)
        self.bubble.topic_requested.connect(self.start_topic_flow)
        self.bubble.settings_requested.connect(self.open_settings)
        self.bubble.permissions_requested.connect(self.open_permissions)
        self.bubble.check_update_requested.connect(lambda: self.check_updates_async(manual=True))
        self.bubble.apply_update_requested.connect(self.apply_pending_update)
        self.bubble.about_requested.connect(self.open_about)
        self.bubble.sync_requested.connect(lambda: self._sync_central_async(notify=True))
        self.bubble.quit_requested.connect(self.quit)

        self.tray.inspect_requested.connect(self.open_launcher)
        self.tray.quick_ask_requested.connect(self.open_quick_ask)
        self.tray.topic_requested.connect(self.start_topic_flow)
        self.tray.settings_requested.connect(self.open_settings)
        self.tray.permissions_requested.connect(self.open_permissions)
        self.tray.check_update_requested.connect(lambda: self.check_updates_async(manual=True))
        self.tray.apply_update_requested.connect(self.apply_pending_update)
        self.tray.balloon_clicked.connect(self._on_tray_balloon_clicked)
        self.tray.about_requested.connect(self.open_about)
        self.tray.sync_requested.connect(lambda: self._sync_central_async(notify=True))
        self.tray.toggle_bubble_requested.connect(self._toggle_bubble)
        self.tray.quit_requested.connect(self.quit)

        self.panel.ask_submitted.connect(self._on_panel_ask)
        self.panel.ask_with_images_submitted.connect(self._on_panel_ask_with_images)
        self.panel.quick_error_requested.connect(self.run_quick_error_check)
        self.panel.suggestion_clicked.connect(self._on_suggestion_clicked)
        self.panel.refresh_suggestions_requested.connect(lambda: self._refresh_suggestions_async(force_ai=True, force_home=True))
        self.panel.show_home_requested.connect(self.show_home_for_active_window)
        self.panel.recapture_requested.connect(self.run_quick_error_check)
        self.panel.cancel_requested.connect(self.cancel_current_turn)
        self.panel.open_uri_requested.connect(self._open_uri_safe)
        self.panel.highlight_requested.connect(self._show_highlight)
        self.panel.step_verify_requested.connect(self._on_step_verify)
        self.panel.ticket_requested.connect(self.show_it_ticket)
        self.panel.new_session_requested.connect(self.reset_to_home)
        self.panel.update_requested.connect(self.apply_pending_update)
        self.panel.dismiss_update_requested.connect(self._on_dismiss_update)
        self.panel.permissions_requested.connect(self.open_permissions)

    def _setup_hotkey(self) -> None:
        if self.hotkey:
            self.hotkey.unregister()
            self.hotkey = None
        spec = str(self.cfg.get("ui.hotkey", "cmd+shift+space")).strip()
        self.bubble.set_hotkey_spec(spec)
        if spec:
            self.hotkey = GlobalHotkey(spec, self.open_launcher)
            self.hotkey.register()

    def _refresh_permission_banner(self) -> None:
        st = check_permissions()
        self.panel.set_permission_warning(
            missing_screen=not st.screen_recording,
            missing_ax=not st.accessibility,
        )

    def start(self) -> None:
        self._remember_external_foreground()
        self.bubble.show()
        self.tray.show()
        QTimer.singleShot(60, self.panel.prewarm)
        self._refresh_permission_banner()
        if sys.platform == "darwin":
            st = check_permissions()
            if not st.all_granted and not self._force_admin_config:
                QTimer.singleShot(450, self.open_permissions)
        if self._force_admin_config:
            QTimer.singleShot(150, self.open_settings)
        just_updated = cleanup_applied_updates(APP_VERSION)
        if just_updated:
            QTimer.singleShot(
                900,
                lambda: self.tray.notify(APP_DISPLAY_NAME, f"Đã cập nhật thành công lên phiên bản v{just_updated}."),
            )
        if self.cfg.get("update.check_on_startup", True) and has_update_source(self.cfg):
            QTimer.singleShot(2500, lambda: self.check_updates_async(manual=False))

    def _warmup_background(self) -> None:
        sources = self.cfg.get("central.sources", []) or []
        if sources and self.cfg.get("central.sync_on_startup", True):
            self._sync_central_async(notify=False)
        try:
            discover(refresh=True)
        except Exception:
            pass

    def _window_key(self, hwnd: int) -> tuple[int, str]:
        if not hwnd:
            return (0, "")
        meta = window_meta(hwnd)
        if meta:
            return (hwnd, str(meta.get("title") or meta.get("owner") or "").strip())
        return (hwnd, "")

    def _remember_external_foreground(self) -> int:
        own = self._own_hwnds()
        fg = root_window(foreground_window(exclude=own))
        if fg and fg not in own and not is_shell_window(fg) and is_real_visible_window(fg):
            self._last_external_hwnd = fg
            self._last_external_key = self._window_key(fg)
        elif not self._last_external_hwnd or not is_real_visible_window(self._last_external_hwnd):
            top = find_topmost_external_window(exclude=own)
            if top:
                self._last_external_hwnd = top
                self._last_external_key = self._window_key(top)
        return self._last_external_hwnd

    def _on_win_event(self, hwnd: int) -> None:
        own = self._own_hwnds()
        root = root_window(hwnd)
        if root and root not in own and not is_shell_window(root) and is_real_visible_window(root):
            fg = root_window(foreground_window(exclude=own))
            if fg and fg not in own and not is_shell_window(fg):
                old_key = self._last_external_key
                new_key = self._window_key(fg)
                self._last_external_hwnd = fg
                self._last_external_key = new_key
                if self.panel.isVisible() and new_key != old_key:
                    self._handle_external_window_changed()
        if self.cfg.get("ui.watch_errors", True) and not self._debounce_err.isActive():
            self._debounce_err.start()

    def _poll_active_window(self) -> None:
        if not self.panel.isVisible():
            return
        self._refresh_permission_banner()
        old_key = self._last_external_key
        fg = self._remember_external_foreground()
        new_key = self._window_key(fg)
        if fg and new_key != old_key:
            self._handle_external_window_changed()

    def _handle_external_window_changed(self) -> None:
        if self.panel.is_showing_home():
            self._refresh_suggestions_async(force_ai=False, force_home=True)
        else:
            self._refresh_suggestions_async(force_ai=False, force_home=False)

    def _check_error_dialogs_async(self) -> None:
        if self._check_running:
            return
        self._check_running = True
        own = self._own_hwnds()

        def run() -> None:
            try:
                found = has_active_error_dialog(exclude_hwnds=own)
                self._sig_error_dot.emit(found)
            finally:
                self._check_running = False

        threading.Thread(target=run, daemon=True).start()

    def _toggle_bubble(self) -> None:
        if self.bubble.isVisible():
            self.bubble.hide()
        else:
            self.bubble.show()

    def open_launcher(self) -> None:
        self._refresh_permission_banner()
        self._remember_external_foreground()
        self.panel.open_near_bubble(self.bubble.geometry())
        self.show_home_for_active_window()

    def show_home_for_active_window(self) -> None:
        self.cancel_current_turn()
        self.bubble.set_busy(False)
        cur_fg = self._remember_external_foreground()
        cur_key = self._window_key(cur_fg)
        live_matches = (
            self._live_peek is not None
            and self._live_peek.window is not None
            and (self._live_peek.window.hwnd, (self._live_peek.window.title or self._live_peek.window.process_name).strip()) == cur_key
        )
        fresh_peek = self._live_peek if live_matches else None
        desc, is_err = (
            self._describe_snapshot(fresh_peek)
            if fresh_peek is not None
            else ("Đang đọc cửa sổ đang mở...", False)
        )
        self.panel.set_context_summary(desc, is_err)
        self.panel.show_home(headline=desc, is_error=is_err)
        self.panel.set_suggestions(build_local_suggestions(fresh_peek))
        self._refresh_suggestions_async(force_ai=False, force_home=True)

    def open_quick_ask(self) -> None:
        self._remember_external_foreground()
        if not self.panel.isVisible():
            self.panel.open_near_bubble(self.bubble.geometry())
            self.show_home_for_active_window()
        self.panel.focus_input()

    def reset_to_home(self) -> None:
        self._history.clear()
        self._last_snapshot_meta = None
        self._last_snap_key = (0, "")
        self._last_diag_log = ""
        self._last_answer = ""
        self.highlight.clear()
        self.show_home_for_active_window()

    def run_quick_error_check(self) -> None:
        self._run_turn(user_text=QUICK_ERROR_PROMPT, recapture=True, force_error_mode=True)

    def _on_suggestion_clicked(self, prompt: str) -> None:
        self._run_turn(user_text=prompt, recapture=True)

    def start_topic_flow(self, topic_key: str) -> None:
        prompt = TOPIC_PROMPTS.get(topic_key, topic_key)
        self._run_turn(user_text=prompt, recapture=True)

    def _on_panel_ask(self, text: str, recapture: bool) -> None:
        cur_fg = self._remember_external_foreground()
        cur_key = self._window_key(cur_fg)
        window_changed = cur_key != self._last_snap_key
        need_snap = recapture or (self._last_snapshot_meta is None) or window_changed
        self._run_turn(user_text=text, recapture=need_snap)

    def _on_panel_ask_with_images(self, text: str, attachments: list) -> None:
        self._run_turn(user_text=text, recapture=False, attached_images=list(attachments))

    def _on_step_verify(self, _step_idx: int, step_note: str) -> None:
        self._run_turn(user_text="", recapture=True, step_verify_note=step_note)

    def cancel_current_turn(self) -> None:
        self._turn_id += 1
        if self._cancel_ev:
            self._cancel_ev.set()

    def _refresh_suggestions_async(self, force_ai: bool = False, force_home: bool = True) -> None:
        target_fg = self._remember_external_foreground()
        own = self._own_hwnds()
        self._suggest_id += 1
        sid = self._suggest_id

        def worker() -> None:
            try:
                peek = peek_active_context(foreground_hwnd=target_fg, own_hwnds=own, ax_timeout_s=0.6)
                self._sig_peek_ready.emit(sid, peek, force_home)

                suggest_mode = str(self.cfg.get("ui.suggest_with_ai", "auto")).lower().strip()
                if not force_ai and suggest_mode != "auto":
                    return
                if not force_home and not self.panel.is_showing_home():
                    return

                sig = context_signature(peek)
                if not force_ai and sig in self._suggest_cache:
                    self._sig_ai_suggest_ready.emit(sid, sig, self._suggest_cache[sig])
                    return

                if not self.fast_llm.base_url:
                    return
                msgs = build_ai_suggest_messages(peek, max_items=3)
                res = self.fast_llm.chat_stream(messages=msgs)
                items = parse_ai_suggestions(res.text, limit=3)
                if items:
                    self._suggest_cache[sig] = items
                    self._sig_ai_suggest_ready.emit(sid, sig, items)
                else:
                    self._sig_ai_suggest_ready.emit(sid, sig, [])
            except Exception as e:
                log.debug("Bỏ qua cập nhật gợi ý AI nền: %s", e)
                self._sig_ai_suggest_ready.emit(sid, (0, "", "", ""), [])

        threading.Thread(target=worker, daemon=True).start()

    def _on_peek_ready(self, sid: int, peek: Snapshot, force_home: bool) -> None:
        if sid != self._suggest_id:
            return
        self._live_peek = peek
        sig = context_signature(peek)
        self._live_sig = sig
        desc, is_err = self._describe_snapshot(peek)

        if force_home or self.panel.is_showing_home():
            self.panel.set_context_summary(desc, is_err)
            if self.panel.is_showing_home():
                cached = self._suggest_cache.get(sig)
                items = cached if cached else build_local_suggestions(peek)
                suggest_mode = str(self.cfg.get("ui.suggest_with_ai", "auto")).lower().strip()
                note = "Đang tinh chỉnh gợi ý bằng AI..." if (not cached and suggest_mode == "auto") else ""
                self.panel.show_home(headline=desc, is_error=is_err)
                self.panel.set_suggestions(items, status_note=note)
        else:
            if peek.window and (peek.window.hwnd, (peek.window.title or peek.window.process_name).strip()) != self._last_snap_key:
                self.panel.show_context_changed_banner(desc)
            else:
                self.panel.hide_context_changed_banner()

    def _on_ai_suggest_ready(self, sid: int, sig: tuple, items: list) -> None:
        if sid != self._suggest_id:
            return
        if items and sig == self._live_sig and self.panel.is_showing_home():
            self.panel.set_suggestions(items, status_note="Gợi ý bởi AI theo màn hình hiện tại")
        elif self.panel.is_showing_home():
            self.panel.set_suggest_status("")

    def _describe_snapshot(self, snap: Snapshot | None) -> tuple[str, bool]:
        if not snap:
            return "Chưa rõ cửa sổ đang mở", False
        if snap.primary_error:
            e = snap.primary_error
            label = e.title or e.process_name or "Hộp thoại lỗi"
            return f"Thông báo lỗi · {label}", True
        if snap.window and (snap.window.title or snap.window.process_name):
            proc = snap.window.process_name or "Cửa sổ"
            title = snap.window.title[:68]
            return (f"{proc} · {title}" if title else proc), False
        return "Toàn màn hình hiện tại", False

    def _run_turn(
        self,
        user_text: str,
        recapture: bool = True,
        step_verify_note: str = "",
        force_error_mode: bool = False,
        attached_images: list[tuple[str, bytes]] | None = None,
    ) -> None:
        self.cancel_current_turn()
        my_turn_id = self._turn_id
        cancel_ev = threading.Event()
        self._cancel_ev = cancel_ev

        user_imgs = list(attached_images or [])
        has_user_imgs = bool(user_imgs)
        if has_user_imgs:
            recapture = False

        target_fg = self._remember_external_foreground()
        cur_key = self._window_key(target_fg)
        if has_user_imgs or cur_key != self._last_snap_key:
            self._history.clear()
            self._last_diag_log = ""
            self._last_answer = ""
            self._last_snapshot_meta = None
            if has_user_imgs:
                self._last_snap_key = (-1, "attached_image")

        self.highlight.clear()
        self.panel.open_near_bubble(self.bubble.geometry())

        own_hwnds = self._own_hwnds()
        if has_user_imgs:
            ctx_desc = (
                f"Ảnh đính kèm · {user_imgs[0][0]}"
                if len(user_imgs) == 1
                else f"{len(user_imgs)} ảnh đính kèm"
            )
            self.panel.begin_turn("Đang xử lý ảnh đính kèm...")
            self.panel.set_context_summary(ctx_desc, False)
        else:
            self.panel.begin_turn("Đang đọc ngữ cảnh màn hình...")
            if recapture:
                self.panel.set_context_summary("Đang quét cửa sổ đang mở...", False)
        self.bubble.set_busy(True)
        self._last_question = user_text

        ax_timeout = float(self.cfg.get("capture.ax_timeout_s", self.cfg.get("capture.uia_timeout_s", 1.2)))
        max_chars = int(self.cfg.get("capture.max_screen_text_chars", 3000))
        send_full = bool(self.cfg.get("capture.send_full_screen", True))
        max_side = int(self.cfg.get("capture.max_image_side", 1600))
        full_side = int(self.cfg.get("capture.full_image_side", 1280))
        history_copy = list(self._history)
        company = dict(self.company_profile)

        open_intent = OpenIntent()
        if user_text and not force_error_mode and not step_verify_note:
            open_intent = detect_open_intent(user_text)
        auto_target = open_intent.target
        allow_open_tool = open_intent.allow_ai_fallback and auto_target is None
        turn_tools = tools_for_turn(allow_open_settings=allow_open_tool)
        opens_left = [1 if allow_open_tool else 0]

        def run_tool(name: str, args_s: str) -> str:
            if name != OPEN_SETTINGS_TOOL:
                return execute_tool(name, args_s, company)
            if opens_left[0] <= 0:
                return execute_tool(name, args_s, company, allow_open_settings=False)
            try:
                args = json.loads(args_s) if isinstance(args_s, str) and args_s.strip() else (args_s or {})
            except Exception:
                args = {}
            tgt = normalize_settings_target(str((args or {}).get("target") or ""))
            if tgt is None:
                return json.dumps({"error": "Mã trang không nằm trong danh sách cho phép."}, ensure_ascii=False)
            opens_left[0] -= 1
            self._sig_open_target.emit(my_turn_id, tgt.key)
            return json.dumps({"ok": True, "opened": tgt.label, "target": tgt.key, "note": tgt.note}, ensure_ascii=False)

        def worker() -> None:
            snap: Snapshot | None = None
            image_urls: list[str] = []
            try:
                attached_count = 0
                if has_user_imgs:
                    for _lbl, raw in user_imgs:
                        if my_turn_id != self._turn_id or cancel_ev.is_set():
                            return
                        try:
                            url, _sz = encode_image_bytes(raw, max_side=max_side, quality=85)
                        except ValueError as exc:
                            raise LLMError(str(exc)) from exc
                        image_urls.append(url)
                    attached_count = len(image_urls)
                    user_imgs.clear()
                elif recapture:
                    snap = take_snapshot(
                        foreground_hwnd=target_fg,
                        own_hwnds=own_hwnds,
                        ax_timeout_s=ax_timeout,
                        max_text_chars=max_chars,
                        capture_full=send_full,
                    )

                if my_turn_id != self._turn_id or cancel_ev.is_set():
                    return

                if snap is not None:
                    self._last_snapshot_meta = snap
                    self._last_snap_key = (
                        (snap.window.hwnd, (snap.window.title or snap.window.process_name).strip())
                        if snap.window
                        else cur_key
                    )
                    desc, is_err = self._describe_snapshot(snap)
                    self._sig_context.emit(my_turn_id, desc, is_err)
                    if is_err:
                        self._sig_error_dot.emit(False)
                    image_urls = snap.image_data_urls(max_side=max_side, full_side=full_side, send_full=send_full)
                    snap.dispose()

                ctx_snap = None if has_user_imgs else (snap or self._last_snapshot_meta)

                system_note = ""
                if auto_target is not None:
                    self._sig_open_target.emit(my_turn_id, auto_target.key)
                    self._sig_status.emit(my_turn_id, f"Đã mở {auto_target.label} — đang soạn hướng dẫn...")
                    extra = f" Lưu ý quyền hạn: {auto_target.note}" if auto_target.note else ""
                    system_note = (
                        f"[Hệ thống đã mở sẵn: {auto_target.label} (`{auto_target.key}`) theo đúng yêu cầu của người dùng. "
                        f"KHÔNG mở lại. Hãy hướng dẫn ngắn gọn 2–4 bước thao tác tiếp theo ngay trong cửa sổ vừa mở "
                        f"để đạt đúng mục đích người dùng hỏi.{extra}]"
                    )

                self._sig_status.emit(my_turn_id, "Đang gửi tới máy chủ AI...")
                env: EnvProfile = discover(refresh=False)

                if force_error_mode:
                    from .brain.intent import IntentResult, Mode, detect_topic

                    blob_parts = []
                    if ctx_snap and ctx_snap.primary_error:
                        blob_parts.extend([ctx_snap.primary_error.title, ctx_snap.primary_error.summary(1000)])
                    if ctx_snap and ctx_snap.window:
                        blob_parts.extend([ctx_snap.window.title, ctx_snap.window.summary(600)])
                    intent = IntentResult(
                        mode=Mode.EXPLAIN_ERROR,
                        topic=detect_topic("\n".join(blob_parts)),
                        has_error_popup=bool(ctx_snap and ctx_snap.primary_error),
                    )
                else:
                    intent = detect_intent(ctx_snap, user_text)

                pb_parts: list[str] = []
                if intent.topic:
                    pb = load_playbook(intent.topic)
                    if pb:
                        pb_parts.append(pb)
                elif intent.has_error_popup or force_error_mode:
                    ce = load_playbook("common_errors")
                    if ce:
                        pb_parts.append(ce)

                search_q_parts = [user_text]
                if ctx_snap and ctx_snap.primary_error:
                    search_q_parts.append(ctx_snap.primary_error.title)
                    search_q_parts.append(ctx_snap.primary_error.summary(400))
                elif ctx_snap and ctx_snap.window:
                    search_q_parts.append(ctx_snap.window.title)
                kb_chunks = self.kb.search(" ".join(p for p in search_q_parts if p), top_k=4)

                prefetched = ""
                if self.llm.tools_mode == "prefetch" and intent.topic:
                    self._sig_status.emit(my_turn_id, "Đang chẩn đoán môi trường máy Mac...")
                    prefetched = prefetch_diagnostics(intent.topic, company)

                msgs = build_messages(
                    intent=intent,
                    env=env,
                    snapshot=ctx_snap,
                    user_text=user_text,
                    image_urls=image_urls,
                    history=history_copy,
                    company_profile=company,
                    playbook_text="\n\n".join(pb_parts),
                    knowledge_chunks=kb_chunks,
                    prefetched_diagnostics=prefetched,
                    step_verify_note=step_verify_note,
                    attached_images_count=attached_count,
                    system_action_note=system_note,
                )
                image_urls.clear()

                res = self.llm.chat_stream(
                    messages=msgs,
                    tools=turn_tools,
                    tool_executor=run_tool,
                    on_token=lambda tok: self._sig_token.emit(my_turn_id, tok),
                    on_status=lambda st: self._sig_status.emit(my_turn_id, st),
                    on_reset_stream=lambda: self._sig_reset_stream.emit(my_turn_id),
                    cancel_event=cancel_ev,
                )
                del msgs
                if my_turn_id != self._turn_id:
                    return
                if res.cancelled:
                    self._sig_done.emit(my_turn_id, res.text, "Đã dừng theo yêu cầu.")
                    return

                all_diag = "\n".join(([prefetched] if prefetched else []) + res.diagnostics_log)
                self._last_diag_log = all_diag
                self._sig_done.emit(my_turn_id, res.text, "")
            except LLMError as e:
                if my_turn_id == self._turn_id:
                    self._sig_done.emit(my_turn_id, "", str(e))
            except Exception as e:
                log.exception("Lỗi xử lý lượt hỏi")
                if my_turn_id == self._turn_id:
                    self._sig_done.emit(my_turn_id, "", f"Đã xảy ra lỗi nội bộ: {e}")
            finally:
                if snap is not None:
                    snap.dispose()
                user_imgs.clear()
                image_urls.clear()

        threading.Thread(target=worker, daemon=True).start()

    def _on_turn_context(self, turn_id: int, desc: str, is_err: bool) -> None:
        if turn_id == self._turn_id:
            self.panel.set_context_summary(desc, is_err)

    def _on_turn_status(self, turn_id: int, text: str) -> None:
        if turn_id == self._turn_id:
            self.panel.set_status(text)

    def _on_turn_token(self, turn_id: int, piece: str) -> None:
        if turn_id == self._turn_id:
            self.panel.append_token(piece)

    def _on_turn_reset_stream(self, turn_id: int) -> None:
        if turn_id == self._turn_id:
            self.panel.reset_stream_for_tool()

    def _on_turn_finished(self, turn_id: int, full_text: str, error_msg: str) -> None:
        if turn_id != self._turn_id:
            return
        self.bubble.set_busy(False)
        meta = self.panel.finish_turn(full_text, error_msg)
        if not error_msg and full_text:
            visible, _ = split_response_meta(full_text)
            self._last_answer = visible
            q_record = self._last_question.strip() or "(Xem ngữ cảnh màn hình)"
            self._history.append({"role": "user", "content": q_record})
            self._history.append({"role": "assistant", "content": visible})
            if len(self._history) > 10:
                self._history = self._history[-10:]

            if meta.highlight_bbox and self.cfg.get("grounding.enabled", True):
                self._show_highlight(meta.highlight_bbox, meta.highlight_label)

    def _on_open_target(self, turn_id: int, key: str) -> None:
        if turn_id != self._turn_id:
            return
        try:
            msg = open_whitelisted_target(key)
            log.info("Mở trang System Settings theo yêu cầu: %s", msg)
        except Exception as e:
            self.tray.notify(APP_DISPLAY_NAME, f"Không mở được trang cài đặt: {e}")

    def _open_uri_safe(self, uri: str) -> None:
        try:
            open_whitelisted_target(uri)
        except Exception as e:
            self.tray.notify(APP_DISPLAY_NAME, f"Không mở được trang cài đặt: {e}")

    def _show_highlight(self, bbox: Any, label: str) -> None:
        snap = self._last_snapshot_meta
        if not bbox or not snap or not snap.target_rect:
            return
        phys = map_bbox_to_physical(
            bbox=tuple(bbox),
            target_rect=snap.target_rect,
            sent_size=snap.target_sent_size,
            coord_mode=str(self.cfg.get("grounding.coord_mode", "auto")),
        )
        self.highlight.show_physical_rect(
            phys,
            label=label,
            seconds=int(self.cfg.get("grounding.show_seconds", 8)),
        )

    def show_it_ticket(self) -> None:
        env = discover(refresh=False)
        contact = str(self.company_profile.get("it_contact") or self.cfg.get("it.contact", "Bộ phận IT Helpdesk"))
        to_email = str(
            self.company_profile.get("it_email") or self.cfg.get("it.email") or DEFAULT_IT_EMAIL
        ).strip() or DEFAULT_IT_EMAIL
        snap = self._last_snapshot_meta or self._live_peek
        subject = build_it_ticket_subject(snapshot=snap, hostname=env.os.computer_name or None)
        ticket = build_it_ticket(
            env=env,
            snapshot=snap,
            user_question=self._last_question,
            ai_summary=self._last_answer,
            diagnostics_log=self._last_diag_log,
            it_contact=contact,
        )
        write_clipboard_text(ticket)
        self.tray.notify(APP_DISPLAY_NAME, f"Đang mở trình Mail soạn thư gửi {to_email}...")

        def worker() -> None:
            method, msg = open_outlook_draft(to_email=to_email, subject=subject, body=ticket)
            self._sig_ticket_result.emit(method, msg, ticket)

        threading.Thread(target=worker, daemon=True).start()

    def _on_ticket_result(self, method: str, msg: str, ticket: str) -> None:
        if method in ("outlook_mac", "mailto"):
            self.tray.notify(APP_DISPLAY_NAME, msg)
            return
        anchor = self.panel.geometry() if self.panel.isVisible() else None
        dlg = TicketDialog(ticket, anchor_rect=anchor)
        dlg.exec()

    def open_permissions(self) -> None:
        dlg = PermissionsDialog()
        dlg.exec()
        self._refresh_permission_banner()

    def open_about(self) -> None:
        dlg = AboutDialog(env=get_cached_env())
        dlg.exec()

    def open_settings(self) -> None:
        pw_dlg = SettingsPasswordDialog()
        if pw_dlg.exec() != SettingsPasswordDialog.DialogCode.Accepted:
            return
        dlg = SettingsDialog(self.cfg)
        dlg.saved.connect(self._reload_config)
        dlg.exec()

    def _reload_config(self) -> None:
        self.cfg = load_config()
        self.company_profile = load_company_profile()
        self.llm = self._build_llm()
        self.fast_llm = self._build_fast_llm()
        allow = self._allow_settings()
        has_central = bool(self.cfg.get("central.sources", []))
        self.bubble.set_allow_local_settings(allow, has_central)
        self.tray.set_allow_local_settings(allow, has_central)
        self._setup_hotkey()
        self._configure_update_timer()
        if has_central:
            self._sync_central_async(notify=False)
        if has_update_source(self.cfg):
            self.check_updates_async(manual=False)

    def _sync_central_async(self, notify: bool = False) -> None:
        sources = list(self.cfg.get("central.sources", []) or [])
        verify_tls = bool(self.cfg.llm.get("verify_tls", True))

        def run() -> None:
            ok, msg = sync_central(sources, verify_tls=verify_tls)
            self._sig_sync_done.emit(ok, msg, notify)

        threading.Thread(target=run, daemon=True).start()

    def _on_sync_finished(self, ok: bool, msg: str, notify: bool) -> None:
        if ok:
            self.cfg = load_config()
            self.company_profile = load_company_profile()
            self.llm = self._build_llm()
            self.fast_llm = self._build_fast_llm()
            allow = self._allow_settings()
            has_central = bool(self.cfg.get("central.sources", []))
            self.bubble.set_allow_local_settings(allow, has_central)
            self.tray.set_allow_local_settings(allow, has_central)
            self.kb.refresh_if_needed()
            if has_update_source(self.cfg):
                self.check_updates_async(manual=False)
        if notify:
            self.tray.notify(APP_DISPLAY_NAME, msg)

    def _configure_update_timer(self) -> None:
        mins = int(self.cfg.get("update.check_interval_minutes", 30) or 0)
        if mins > 0:
            self._update_timer.setInterval(max(5, mins) * 60_000)
            self._update_timer.start()
        else:
            self._update_timer.stop()

    def check_updates_async(self, manual: bool = False) -> None:
        if self._update_busy:
            return
        if manual:
            self.tray.notify(APP_DISPLAY_NAME, "Đang kiểm tra bản cập nhật mới...")

        def run() -> None:
            info, msg = fetch_update_info(self.cfg)
            if info is not None and not info.ready and bool(self.cfg.get("update.auto_download", True)):
                try:
                    info = stage_update(info, self.cfg)
                except Exception as e:
                    log.warning("Tải sẵn bản cập nhật %s thất bại: %s", info.version, e)
            self._sig_update_checked.emit(info, manual, msg)

        threading.Thread(target=run, daemon=True).start()

    def _on_update_checked(self, info: Any, manual: bool, msg: str) -> None:
        if info is None:
            self._pending_update = None
            self.bubble.set_update_available(None)
            self.tray.set_update_available(None)
            self.panel.hide_update_banner()
            if manual:
                self.tray.notify(APP_DISPLAY_NAME, msg or f"Đang dùng bản mới nhất (v{APP_VERSION}).")
            return

        self._pending_update = info
        self.bubble.set_update_available(info.version)
        self.tray.set_update_available(info.version)
        if self._update_dismissed_ver != info.version or manual:
            self.panel.show_update_banner(info.version, info.notes, ready=info.ready)

        should_notify = manual or (self._notified_update_ver != info.version)
        if should_notify:
            self._notified_update_ver = info.version
            self.tray.notify(APP_DISPLAY_NAME, "Có phiên bản mới, cập nhật ngay")

    def _on_dismiss_update(self) -> None:
        if self._pending_update is not None:
            self._update_dismissed_ver = self._pending_update.version

    def _on_tray_balloon_clicked(self) -> None:
        if self._pending_update is not None:
            self.open_launcher()
            self.panel.show_update_banner(
                self._pending_update.version,
                self._pending_update.notes,
                ready=self._pending_update.ready,
            )

    def apply_pending_update(self) -> None:
        if self._update_busy:
            return
        info = self._pending_update
        if info is None:
            self.check_updates_async(manual=True)
            return
        if info.ready and info.staged_path is not None:
            self._launch_staged_update(info)
            return

        self._update_busy = True
        self.panel.open_near_bubble(self.bubble.geometry())
        self.panel.show_update_banner(info.version, info.notes, ready=False)
        self.panel.set_update_download_progress(0)

        def run() -> None:
            try:
                staged = stage_update(info, self.cfg, on_progress=self._sig_update_progress.emit)
                self._sig_update_ready_run.emit(staged, "")
            except Exception as e:
                self._sig_update_ready_run.emit(None, str(e))

        threading.Thread(target=run, daemon=True).start()

    def _on_update_ready_run(self, staged: Any, err: str) -> None:
        self._update_busy = False
        if err or staged is None:
            if self._pending_update is not None:
                self.panel.show_update_banner(self._pending_update.version, self._pending_update.notes, ready=False)
            self.tray.notify(APP_DISPLAY_NAME, f"Không tải được bản cập nhật: {err}")
            return
        self._pending_update = staged
        self._launch_staged_update(staged)

    def _launch_staged_update(self, info: UpdateInfo) -> None:
        self._update_busy = True
        try:
            launch_update_and_prepare_restart(info)
            QTimer.singleShot(80, self.quit)
        except Exception as e:
            self._update_busy = False
            self.tray.notify(APP_DISPLAY_NAME, f"Không khởi chạy được bản cập nhật: {e}")

    def quit(self) -> None:
        self.cancel_current_turn()
        self._fg_watch_timer.stop()
        self._sync_timer.stop()
        self._update_timer.stop()
        self._win_hook.stop()
        if self.hotkey:
            self.hotkey.unregister()
        self.highlight.clear()
        self.panel.close()
        self.bubble.close()
        self.qapp.quit()
