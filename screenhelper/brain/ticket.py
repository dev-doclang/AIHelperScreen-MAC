"""Soạn phiếu hỗ trợ 'Chuyển IT' trên macOS và mở thẳng Microsoft Outlook for Mac / Mail.app (kèm Clipboard)."""
from __future__ import annotations

from datetime import datetime
import getpass
import logging
import os
from pathlib import Path
import socket
import subprocess
import sys
import urllib.parse

from ..capture.snapshot import Snapshot
from ..env.discovery import EnvProfile
from .suggestions import QUICK_ERROR_PROMPT

log = logging.getLogger(__name__)

DEFAULT_IT_EMAIL = "helpdesk@anhkhuewatch.com.vn"
TICKET_TITLE = "Hỗ trợ kỹ thuật"


def build_it_ticket_subject(snapshot: Snapshot | None = None, hostname: str | None = None) -> str:
    host = (hostname or socket.gethostname() or "Mac").strip()
    detail = ""
    if snapshot:
        if snapshot.primary_error:
            detail = (snapshot.primary_error.title or snapshot.primary_error.process_name or "").strip()
        elif snapshot.window:
            detail = (snapshot.window.title or snapshot.window.process_name or "").strip()
    if detail:
        if len(detail) > 60:
            detail = detail[:57].rstrip() + "..."
        return f"[{TICKET_TITLE}] {detail} - {host}"
    return f"[{TICKET_TITLE}] Yêu cầu kiểm tra sự cố máy Mac {host}"


def build_it_ticket(
    env: EnvProfile,
    snapshot: Snapshot | None = None,
    user_question: str = "",
    ai_summary: str = "",
    diagnostics_log: str = "",
    it_contact: str = "",
) -> str:
    now = datetime.now().strftime("%d/%m/%Y %H:%M")
    host = env.os.computer_name or socket.gethostname()
    user = getpass.getuser()

    context_label = ""
    if snapshot:
        if snapshot.primary_error and (snapshot.primary_error.process_name or snapshot.primary_error.title):
            context_label = snapshot.primary_error.title or snapshot.primary_error.process_name
        elif snapshot.window and (snapshot.window.title or snapshot.window.process_name):
            context_label = snapshot.window.title or snapshot.window.process_name
            if len(context_label) > 70:
                context_label = context_label[:67].rstrip() + "..."

    recipient = (it_contact or "bộ phận IT Helpdesk").strip()
    if recipient.lower().startswith("bộ phận"):
        salutation = f"Kính gửi {recipient},"
    else:
        salutation = f"Kính gửi bộ phận IT Helpdesk ({recipient}),"

    intro = (
        f"Hiện tại tôi đang gặp sự cố khi làm việc với \"{context_label}\" trên máy Mac và cần bộ phận IT hỗ trợ kiểm tra."
        if context_label
        else "Hiện tại máy MacBook của tôi đang gặp sự cố trong quá trình làm việc và cần bộ phận IT hỗ trợ kiểm tra."
    )

    lines = [
        salutation,
        "",
        intro,
        "",
        "Dưới đây là thông tin chi tiết để bộ phận IT tiện nắm tình hình:",
    ]

    clean_q = (user_question or "").strip()
    if clean_q and (clean_q == QUICK_ERROR_PROMPT or "Chủ động gọi tool chẩn đoán" in clean_q):
        clean_q = "Người dùng kiểm tra lỗi nhanh trên màn hình Mac và cần bộ phận IT hỗ trợ xử lý."
    if clean_q:
        lines.append("")
        lines.append("Mô tả vấn đề:")
        lines.append(clean_q)

    lines.append("")
    lines.append("Thông tin máy Mac:")
    lines.append(f"- Thời gian ghi nhận: {now}")
    lines.append(f"- Tên máy: {host}")
    lines.append(f"- Tài khoản: {user}")
    lines.append(f"- Hệ điều hành: {env.os.friendly_name}")

    if snapshot:
        if snapshot.window:
            lines.append(f"- Ứng dụng đang mở: {snapshot.window.process_name} ({snapshot.window.title})")
        if snapshot.primary_error:
            err = snapshot.primary_error
            lines.append(f"- Hộp thoại lỗi: {err.title} ({err.process_name})")
            raw_err = err.summary(1000).strip()
            if raw_err:
                lines.append("")
                lines.append("Nội dung thông báo lỗi:")
                lines.append(raw_err)

    lines.append("")
    lines.append("Hiện trạng hệ thống (tự động ghi nhận):")
    lines.append(env.to_prompt_summary(include_vpn=True))

    if diagnostics_log.strip():
        lines.append("")
        lines.append("Kết quả kiểm tra nhanh:")
        lines.append(diagnostics_log.strip()[:1200])

    if ai_summary.strip():
        short_ai = ai_summary.strip()
        if len(short_ai) > 900:
            short_ai = short_ai[:900] + "…"
        lines.append("")
        lines.append("Nhận định sơ bộ từ AI Screen Helper:")
        lines.append(short_ai)

    lines.extend(
        [
            "",
            "Kính mong bộ phận IT xem xét và hỗ trợ xử lý giúp tôi. Nếu cần thêm thông tin hoặc hình ảnh màn hình, tôi sẽ cung cấp ngay.",
            "",
            "Xin chân thành cảm ơn.",
            "",
            "Trân trọng,",
            user,
            f"Máy Mac: {host}",
        ]
    )
    return "\n".join(lines)


def build_mailto_url(to_email: str, subject: str, body: str, max_url_len: int = 4000) -> str:
    """Tạo URI ``mailto:`` an toàn (cắt gọn phần thân nếu vượt giới hạn độ dài URL)."""
    to_clean = (to_email or DEFAULT_IT_EMAIL).strip()
    subj_enc = urllib.parse.quote(subject, safe="")
    prefix = f"mailto:{to_clean}?subject={subj_enc}&body="

    norm_body = body.replace("\r\n", "\n")
    encoded_body = urllib.parse.quote(norm_body, safe="")
    if len(prefix) + len(encoded_body) <= max_url_len:
        return prefix + encoded_body

    note = "\n\n[Nội dung đầy đủ đã được sao chép vào Clipboard — nhấn ⌘+V để dán đầy đủ.]"
    budget = max(100, max_url_len - len(prefix) - len(urllib.parse.quote(note, safe="")))
    trimmed = norm_body
    while trimmed and len(urllib.parse.quote(trimmed, safe="")) > budget:
        trimmed = trimmed[: max(0, int(len(trimmed) * 0.8))]
    cut_nl = trimmed.rfind("\n")
    if cut_nl > 60:
        trimmed = trimmed[:cut_nl]
    return prefix + urllib.parse.quote(trimmed + note, safe="")


_OUTLOOK_APPLESCRIPT = """
set toAddr to system attribute "SH_MAIL_TO"
set subjText to system attribute "SH_MAIL_SUBJ"
set bodyText to system attribute "SH_MAIL_BODY"
tell application "Microsoft Outlook"
    set newMsg to make new outgoing message with properties {subject:subjText, plain text content:bodyText}
    make new recipient at newMsg with properties {email address:{address:toAddr}}
    open newMsg
    activate
end tell
"""


def open_outlook_draft(to_email: str, subject: str, body: str) -> tuple[str, str]:
    """Ưu tiên mở cửa sổ soạn mail bằng Microsoft Outlook for Mac (AppleScript truyền qua env an toàn),
    sau đó tự dự phòng sang ``mailto:`` (Mail.app / New Outlook / trình mail mặc định của macOS).

    Trả về ``(method, message)`` với ``method`` ∈ ``{"outlook_mac", "mailto", "failed"}``.
    """
    target_email = (to_email or DEFAULT_IT_EMAIL).strip() or DEFAULT_IT_EMAIL

    if sys.platform != "darwin":
        return "failed", "Chức năng mở trình mail macOS chỉ chạy trên máy Mac."

    # 1. Microsoft Outlook for Mac qua osascript (không nối chuỗi để chống AppleScript injection tuyệt đối)
    if Path("/Applications/Microsoft Outlook.app").is_dir():
        try:
            proc_env = os.environ.copy()
            proc_env["SH_MAIL_TO"] = target_email.replace("\x00", "")
            proc_env["SH_MAIL_SUBJ"] = subject.replace("\x00", "")
            proc_env["SH_MAIL_BODY"] = body.replace("\x00", "")
            cp = subprocess.run(
                ["/usr/bin/osascript", "-e", _OUTLOOK_APPLESCRIPT],
                capture_output=True,
                text=True,
                timeout=6.0,
                env=proc_env,
            )
            if cp.returncode == 0:
                return "outlook_mac", f"Đã mở Microsoft Outlook soạn mail gửi {target_email}"
            log.info("Outlook AppleScript trả mã %s (%s), chuyển sang mailto:", cp.returncode, (cp.stderr or "").strip())
        except Exception as e:
            log.warning("Không mở được Outlook AppleScript (%s), chuyển sang mailto:", e)

    # 2. Fallback: mailto: qua /usr/bin/open (hỗ trợ New Outlook for Mac, Apple Mail, Thunderbird, Spark...)
    try:
        uri = build_mailto_url(target_email, subject, body)
        cp = subprocess.run(["/usr/bin/open", uri], capture_output=True, text=True, timeout=4.0)
        if cp.returncode == 0:
            return "mailto", f"Đã mở ứng dụng Mail gửi {target_email} (nội dung đầy đủ đã chép vào Clipboard)"
        return "failed", (cp.stderr or "Lệnh open mailto thất bại").strip()
    except Exception as e:
        log.warning("Không mở được mailto: %s", e)
        return "failed", str(e)
