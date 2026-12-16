"""Đọc ngữ cảnh cửa sổ trên macOS qua Quartz + Accessibility API (AXUIElement) và nhận diện hộp thoại lỗi.

Nếu người dùng chưa cấp quyền Accessibility, ``text_unavailable=True`` và ứng dụng vẫn đọc được tên app,
khung tọa độ cửa sổ từ Quartz cùng ảnh chụp màn hình để gửi AI.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re
import sys
import threading
import time
from typing import Any

from . import macutil as m
from .permissions import is_accessibility_trusted

log = logging.getLogger(__name__)

ERROR_KEYWORDS = [
    "error",
    "lỗi",
    "failed",
    "failure",
    "fail",
    "exception",
    "không thể",
    "cannot",
    "can't",
    "can’t",
    "could not",
    "couldn't",
    "couldn’t",
    "unable",
    "denied",
    "từ chối",
    "permission",
    "not responding",
    "không phản hồi",
    "quit unexpectedly",
    "thoát đột ngột",
    "crash",
    "invalid",
    "không hợp lệ",
    "not found",
    "không tìm thấy",
    "missing",
    "sự cố",
    "problem",
    "there was a problem connecting to the server",
    "timed out",
    "timeout",
    "hết thời gian",
    "unexpected",
    "không mong muốn",
    "thất bại",
    "fatal",
    "corrupt",
    "damaged",
    "hỏng",
    "không kết nối",
    "disconnected",
    "unlicensed",
    "activate office",
    "chưa được kích hoạt",
    "malicious software",
    "disk is almost full",
    "connection refused",
    "unreachable",
    "cảnh báo",
    "warning",
]
HEX_CODE_RE = re.compile(r"\b(?:0x[0-9a-fA-F]{4,8}|OSStatus\s+error\s+-?[0-9]+)\b", re.IGNORECASE)
_KW_RE = re.compile("|".join(re.escape(k) for k in ERROR_KEYWORDS), re.IGNORECASE)

DIALOG_ROLES = {"AXSheet", "AXDialog"}
DIALOG_SUBROLES = {"AXDialog", "AXSystemDialog", "AXFloatingWindow"}
ERROR_PROCESSES = {
    "problem reporter",
    "coreservicesuiagent",
    "usernotificationcenter",
    "securityagent",
}

TEXT_BEARING_ROLES = {
    "AXStaticText",
    "AXButton",
    "AXLink",
    "AXHeading",
    "AXMenuItem",
    "AXPopUpButton",
    "AXRadioButton",
    "AXCheckBox",
    "AXTab",
    "AXCell",
    "AXGroup",
}
VALUE_BEARING_ROLES = {
    "AXTextField",
    "AXTextArea",
    "AXComboBox",
    "AXStaticText",
}

ERROR_THRESHOLD = 3


@dataclass
class WindowInfo:
    hwnd: int  # CGWindowID trên macOS (giữ tên trường `hwnd` để tương thích đồng nhất với toàn bộ brain/UI)
    title: str
    class_name: str
    process_name: str
    rect: tuple[int, int, int, int] | None
    texts: list[str] = field(default_factory=list)
    is_dialog: bool = False
    icon: str | None = None
    error_score: int = 0
    text_unavailable: bool = False
    pid: int = 0
    bundle_id: str = ""

    @property
    def text_blob(self) -> str:
        return "\n".join(self.texts)

    def summary(self, max_chars: int = 3000) -> str:
        blob = self.text_blob
        if len(blob) > max_chars:
            blob = blob[:max_chars] + "…"
        return blob


def keyword_hits(text: str) -> int:
    return len(_KW_RE.findall(text or "")) + 2 * len(HEX_CODE_RE.findall(text or ""))


def score_error(info: WindowInfo) -> int:
    s = 0
    proc = (info.process_name or "").lower()
    cls = (info.class_name or "").lower()
    if info.is_dialog or any(k in cls for k in ("axsheet", "axdialog", "axsystemdialog")):
        s += 1
    if info.icon == "error":
        s += 3
    elif info.icon == "warning":
        s += 1
    if proc in ERROR_PROCESSES:
        s += 4
    low_title = (info.title or "").lower()
    if "not responding" in low_title or "không phản hồi" in low_title or "quit unexpectedly" in low_title:
        s += 4
    if _KW_RE.search(info.title or ""):
        s += 2
    body = info.text_blob
    body_hits = len(set(x.lower() for x in _KW_RE.findall(body)))
    if body_hits >= 2:
        s += 3
    elif body_hits == 1:
        s += 2
    if HEX_CODE_RE.search(body) or HEX_CODE_RE.search(info.title or ""):
        s += 2
    return s


def _ax_attr(ax_mod: Any, elem: Any, attr: str) -> Any:
    try:
        err, val = ax_mod.AXUIElementCopyAttributeValue(elem, attr, None)
        if err == 0:
            return val
    except Exception:
        pass
    return None


def _read_ax_window_tree(
    pid: int,
    target_title: str,
    target_rect: tuple[int, int, int, int] | None,
    timeout_s: float,
    max_chars: int,
) -> tuple[list[str] | None, str, bool]:
    """Duyệt cây Accessibility của tiến trình ``pid`` trong thread có giới hạn thời gian.

    Trả về ``(texts_or_none, role_subrole, is_dialog)``.
    """
    if sys.platform != "darwin" or pid <= 0 or not is_accessibility_trusted(prompt=False):
        return (None, "", False)

    state: dict[str, Any] = {"ok": False, "texts": [], "role": "", "is_dialog": False}

    def _worker() -> None:
        try:
            import ApplicationServices as AS  # type: ignore[import-not-found]

            app_el = AS.AXUIElementCreateApplication(pid)
            if app_el is None:
                return

            deadline = time.monotonic() + timeout_s
            candidates: list[Any] = []
            for attr in ("AXFocusedWindow", "AXMainWindow"):
                w = _ax_attr(AS, app_el, attr)
                if w is not None and w not in candidates:
                    candidates.append(w)
            all_wins = _ax_attr(AS, app_el, "AXWindows") or []
            for w in all_wins:
                if w not in candidates:
                    candidates.append(w)

            if not candidates:
                return

            chosen = candidates[0]
            if target_title:
                for w in candidates:
                    wt = str(_ax_attr(AS, w, "AXTitle") or "").strip()
                    if wt and wt == target_title:
                        chosen = w
                        break

            role = str(_ax_attr(AS, chosen, "AXRole") or "AXWindow")
            subrole = str(_ax_attr(AS, chosen, "AXSubrole") or "")
            modal = bool(_ax_attr(AS, chosen, "AXModal") or False)
            is_dlg = (role in DIALOG_ROLES) or (subrole in DIALOG_SUBROLES) or modal

            sheet_texts: list[str] = []
            normal_texts: list[str] = []
            seen: set[str] = set()
            total_chars = 0

            def _walk(node: Any, depth: int, inside_sheet: bool) -> None:
                nonlocal total_chars, is_dlg, subrole
                if depth > 11 or time.monotonic() > deadline or total_chars >= max_chars or node is None:
                    return
                n_role = str(_ax_attr(AS, node, "AXRole") or "")
                n_sub = str(_ax_attr(AS, node, "AXSubrole") or "")
                in_alert = inside_sheet or (n_role in DIALOG_ROLES) or (n_sub in ("AXDialog", "AXSystemDialog"))
                if in_alert:
                    is_dlg = True
                    if not subrole and n_role == "AXSheet":
                        subrole = "AXSheet"

                pieces: list[str] = []
                if n_role in TEXT_BEARING_ROLES:
                    for k in ("AXTitle", "AXDescription"):
                        v = _ax_attr(AS, node, k)
                        if isinstance(v, str) and v.strip():
                            pieces.append(v.strip())
                if n_role in VALUE_BEARING_ROLES:
                    val = _ax_attr(AS, node, "AXValue")
                    if isinstance(val, str) and val.strip():
                        pieces.append(val.strip()[:1500])

                for txt in pieces:
                    if txt and txt not in seen:
                        seen.add(txt)
                        if in_alert:
                            sheet_texts.append(txt)
                        else:
                            normal_texts.append(txt)
                        total_chars += len(txt)

                children = _ax_attr(AS, node, "AXChildren") or []
                # Ưu tiên duyệt AXSheet con trước để không bỏ lỡ thông báo lỗi đính trên cửa sổ tài liệu lớn
                sheets_first = sorted(
                    list(children)[:80],
                    key=lambda c: 0 if str(_ax_attr(AS, c, "AXRole") or "") == "AXSheet" else 1,
                )
                for ch in sheets_first:
                    if time.monotonic() > deadline or total_chars >= max_chars:
                        break
                    _walk(ch, depth + 1, in_alert)

            _walk(chosen, 0, is_dlg)
            state["texts"] = sheet_texts + normal_texts
            state["role"] = f"{role}:{subrole}" if subrole else role
            state["is_dialog"] = is_dlg
            state["ok"] = True
        except Exception as e:
            log.debug("AXUIElement duyệt lỗi: %s", e)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join(timeout_s + 0.35)
    if not state["ok"] and not state["texts"]:
        return (None, "", False)
    return (state["texts"], state["role"], bool(state["is_dialog"]))


def _looks_compact_dialog_rect(rect: tuple[int, int, int, int] | None, layer: int = 0) -> bool:
    if layer > 0:
        return True
    if not rect:
        return False
    w = rect[2] - rect[0]
    h = rect[3] - rect[1]
    return 140 <= w <= 760 and 80 <= h <= 460


def window_info(
    hwnd: int,
    deep: bool = True,
    timeout_s: float = 1.2,
    max_chars: int = 3000,
    meta: dict[str, Any] | None = None,
) -> WindowInfo:
    wmeta = meta or m.window_meta(hwnd)
    if not wmeta:
        return WindowInfo(
            hwnd=hwnd,
            title="",
            class_name="",
            process_name="",
            rect=None,
            text_unavailable=True,
        )

    pid = int(wmeta.get("pid", 0) or 0)
    title = str(wmeta.get("title", "") or "")
    owner = str(wmeta.get("owner", "") or "")
    rect = wmeta.get("rect")
    layer = int(wmeta.get("layer", 0) or 0)

    info = WindowInfo(
        hwnd=hwnd,
        title=title,
        class_name="CGWindow" if layer == 0 else f"CGWindow:Layer{layer}",
        process_name=owner,
        rect=rect,
        is_dialog=_looks_compact_dialog_rect(rect, layer) or (owner.lower() in ERROR_PROCESSES),
        pid=pid,
    )

    texts: list[str] = []
    if title:
        texts.append(title)

    if deep and pid > 0:
        ax_texts, ax_role, ax_is_dlg = _read_ax_window_tree(pid, title, rect, timeout_s=timeout_s, max_chars=max_chars)
        if ax_role:
            info.class_name = ax_role
        if ax_is_dlg:
            info.is_dialog = True
        if ax_texts is None and len(texts) <= 1:
            info.text_unavailable = True
        elif ax_texts:
            for t in ax_texts:
                if t not in texts:
                    texts.append(t)

    info.texts = texts
    info.error_score = score_error(info)
    return info


def find_error_dialogs(exclude: set[int] | None = None, max_windows: int = 25) -> list[WindowInfo]:
    """Quét nhanh các cửa sổ đang hiển thị trên macOS để phát hiện hộp thoại cảnh báo / lỗi."""
    excl = exclude or set()
    found: list[WindowInfo] = []
    wins = m.list_onscreen_window_dicts(exclude_window_ids=excl)[:max_windows]
    fg_pid, _, _ = m.frontmost_app_info()

    for idx, wmeta in enumerate(wins):
        wid = int(wmeta["hwnd"])
        owner_low = str(wmeta["owner"]).lower()
        title_low = str(wmeta["title"]).lower()
        compact = _looks_compact_dialog_rect(wmeta.get("rect"), int(wmeta.get("layer", 0)))
        is_front_app = fg_pid > 0 and int(wmeta.get("pid", 0)) == fg_pid

        candidate = (
            owner_low in ERROR_PROCESSES
            or compact
            or "not responding" in title_low
            or "không phản hồi" in title_low
            or "error" in title_low
            or "lỗi" in title_low
            or (is_front_app and idx == 0)
        )
        if not candidate:
            continue

        info = window_info(wid, deep=True, timeout_s=0.55, max_chars=1800, meta=wmeta)
        if info.error_score >= ERROR_THRESHOLD:
            found.append(info)

    found.sort(key=lambda i: -i.error_score)
    return found
