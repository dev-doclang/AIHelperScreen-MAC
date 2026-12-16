"""Phân loại ý định của lần bấm / câu hỏi trên macOS để chọn đúng prompt, tool và playbook."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..capture.snapshot import Snapshot


class Mode(str, Enum):
    EXPLAIN_ERROR = "explain_error"
    SUGGEST = "suggest"
    ASK = "ask"
    IT_TASK = "it_task"


class ItTopic(str, Enum):
    PRINTER = "printer"
    OFFICE = "office"
    VPN = "vpn"
    NETWORK = "network"


def fold_vi(text: str) -> str:
    """Chuyển về chữ thường, bỏ dấu tiếng Việt (kể cả đ → d) để khớp từ khóa không dấu."""
    if not text:
        return ""
    s = text.lower().replace("đ", "d")
    s = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")


_TOPIC_PATTERNS: list[tuple[ItTopic, re.Pattern[str]]] = [
    (
        ItTopic.PRINTER,
        re.compile(
            r"\b(may in|printer|cups|airprint|lpstat|in an|khong in duoc|lenh in|ket giay|offline printer|print center|printserver)\b"
        ),
    ),
    (
        ItTopic.VPN,
        re.compile(
            r"\b(vpn|forticlient|anyconnect|secure client|globalprotect|openvpn|tunnelblick|wireguard|tailscale|netbird|warp|mang noi bo)\b"
        ),
    ),
    (
        ItTopic.OFFICE,
        re.compile(
            r"\b(kich hoat|active|activate|ban quyen|unlicensed|activate microsoft|volume license|serializer)\b.*\b(word|excel|powerpoint|outlook|office|365)\b"
            r"|\b(word|excel|powerpoint|outlook|office|365)\b.*\b(kich hoat|active|activate|ban quyen|unlicensed|het han|view only)\b"
            r"|\b(unlicensed product|activate office to create and edit)\b"
        ),
    ),
    (
        ItTopic.NETWORK,
        re.compile(
            r"\b(mat mang|khong vao duoc mang|khong co internet|no internet|wifi|wi-fi|ethernet|dns|gateway|mang cham|rot mang|self-assigned ip|169\.254|there was a problem connecting to the server|could not open a connection|connection timed out|host unreachable|smb://)\b"
        ),
    ),
]


def detect_topic(text: str) -> ItTopic | None:
    folded = fold_vi(text)
    for topic, pat in _TOPIC_PATTERNS:
        if pat.search(folded):
            return topic
    return None


@dataclass
class IntentResult:
    mode: Mode
    topic: ItTopic | None = None
    has_error_popup: bool = False


def detect_intent(snapshot: Snapshot | None, user_text: str = "") -> IntentResult:
    clean = (user_text or "").strip()
    has_err = bool(snapshot and snapshot.primary_error is not None)

    screen_context = ""
    if snapshot:
        parts = []
        if snapshot.primary_error:
            parts.append(snapshot.primary_error.title)
            parts.append(snapshot.primary_error.summary(1000))
        if snapshot.window:
            parts.append(snapshot.window.title)
        screen_context = "\n".join(parts)

    if clean:
        topic = detect_topic(clean) or detect_topic(screen_context)
        if detect_topic(clean) is not None:
            return IntentResult(mode=Mode.IT_TASK, topic=topic, has_error_popup=has_err)
        return IntentResult(mode=Mode.ASK, topic=topic, has_error_popup=has_err)

    if has_err:
        return IntentResult(mode=Mode.EXPLAIN_ERROR, topic=detect_topic(screen_context), has_error_popup=True)

    return IntentResult(mode=Mode.SUGGEST, topic=detect_topic(screen_context), has_error_popup=False)
