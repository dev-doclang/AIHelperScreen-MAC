"""Sinh tin nhắn mẫu / gợi ý câu hỏi theo đúng ngữ cảnh cửa sổ macOS đang mở (2 tầng: tức thì + AI text-only)."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .intent import ItTopic, detect_topic

if TYPE_CHECKING:
    from ..capture.snapshot import Snapshot

QUICK_ERROR_LABEL = "Kiểm tra lỗi nhanh"
QUICK_ERROR_PROMPT = (
    "Đọc kỹ màn hình Mac hiện tại để xác định đúng lỗi hoặc sự cố đang xảy ra. "
    "Chủ động gọi tool chẩn đoán hệ thống macOS chỉ đọc phù hợp (nhật ký lỗi DiagnosticReports / Unified Log, "
    "sức khỏe hệ thống/tiến trình/ổ đĩa, dịch vụ launchd, cổng dịch vụ máy chủ, máy in CUPS hoặc Office for Mac) "
    "để kiểm chứng nguyên nhân gốc bằng dữ liệu thật và loại trừ giả thuyết sai trước khi hướng dẫn cách xử lý cụ thể (không cần quyền Admin)."
)

HOST_EXTRACT_RE = re.compile(
    r"(?:(?:cannot\s+connect\s+to\s+|connect\s+to\s+|connecting\s+to\s+the\s+server\s+[\"“']?|server[:\s]+|máy\s+chủ[:\s]+)(?:(?:smb|afp|https?)://)?|(?:smb|afp)://|\\\\)(?:[A-Za-z0-9._-]+@)?([A-Za-z0-9][A-Za-z0-9._-]{2,60})",
    re.IGNORECASE,
)
HEX_ERR_RE = re.compile(r"\b(?:0x[0-9a-fA-F]{4,8}|-[0-9]{2,5})\b")


@dataclass(frozen=True)
class SuggestionItem:
    label: str
    prompt: str


def context_signature(snap: Snapshot | None) -> tuple[int, str, str, str]:
    """Khóa nhận diện duy nhất cho màn hình hiện tại (dùng để cache gợi ý & phát hiện đổi cửa sổ)."""
    if not snap:
        return (0, "", "", "")
    target = snap.target_window
    if not target:
        return (0, "", "", "")
    text_sig = hashlib.sha1((target.summary(600) or "").encode("utf-8", errors="ignore")).hexdigest()[:10]
    return (target.hwnd, target.process_name.lower(), target.title.strip(), text_sig)


def _extract_host(text: str) -> str | None:
    stoplist = {"sql", "server", "the", "and", "for", "host", "network", "database", "printer", "macos", "local", "finder"}
    for m in HOST_EXTRACT_RE.finditer(text or ""):
        h = m.group(1).strip(".,;:'\"()[]{}“”")
        if h.lower() in stoplist:
            continue
        return h
    return None


def build_local_suggestions(snap: Snapshot | None, limit: int = 3) -> list[SuggestionItem]:
    """Tạo ngay 3 câu gợi ý phù hợp nhất với cửa sổ macOS hiện tại mà không cần gọi server."""
    items: list[SuggestionItem] = []

    target = snap.target_window if snap else None
    proc = (target.process_name or "").lower() if target else ""
    title = (target.title or "").strip() if target else ""
    body = target.summary(1200) if target else ""
    blob = f"{title}\n{body}"
    topic = detect_topic(blob)
    host = _extract_host(blob)
    err_code_m = HEX_ERR_RE.search(blob)
    err_code = err_code_m.group(0) if err_code_m else ""

    if host and any(k in blob.lower() for k in ("smb", "connect", "server", "sql", "máy chủ")):
        items.append(
            SuggestionItem(
                label=f"Kiểm tra kết nối tới {host}",
                prompt=f"Kiểm tra phân giải DNS, cổng dịch vụ tới máy chủ {host} và nhật ký lỗi ứng dụng để xác định nguyên nhân.",
            )
        )

    if err_code and (err_code.startswith("0x") or "error" in blob.lower() or "lỗi" in blob.lower()):
        items.append(
            SuggestionItem(
                label=f"Giải thích mã lỗi {err_code}",
                prompt=f"Giải thích nguyên nhân mã lỗi {err_code} đang hiện trên màn hình Mac và các bước tự xử lý không cần Admin.",
            )
        )

    if topic == ItTopic.PRINTER:
        items.append(SuggestionItem("Kiểm tra máy in & hàng đợi", "Kiểm tra trạng thái máy in CUPS, kết nối và các lệnh in đang bị kẹt giúp tôi."))
        items.append(SuggestionItem("Hướng dẫn đặt máy in mặc định", "Hướng dẫn tôi cách chọn lại máy in mặc định trong System Settings trên macOS."))
    elif topic == ItTopic.VPN:
        items.append(SuggestionItem("Kiểm tra trạng thái VPN", "Kiểm tra phần mềm VPN trên Mac đang bật hay tắt và có vào được mạng nội bộ chưa."))
        items.append(SuggestionItem("Cách kết nối lại VPN", "Hướng dẫn từng bước kết nối lại VPN công ty trên MacBook này."))
    elif topic == ItTopic.OFFICE:
        items.append(SuggestionItem("Kiểm tra bản quyền Office", "Kiểm tra trạng thái bản quyền Office for Mac trên máy và kiểu kích hoạt hiện tại."))
        items.append(SuggestionItem("Cách đăng nhập lại Word/Excel", "Hướng dẫn tôi cách đăng nhập/kích hoạt hợp lệ Office trên Mac mà không cần quyền Admin."))
    elif topic == ItTopic.NETWORK:
        items.append(SuggestionItem("Kiểm tra kết nối mạng & DNS", "Chạy kiểm tra kết nối Wi-Fi/LAN, gateway, Internet và DNS trên máy Mac hiện tại giúp tôi."))

    if any(k in proc for k in ("azuredatastudio", "dbeaver", "tableplus", "datagrip")):
        items.append(SuggestionItem("Giải thích màn hình Database này", "Đọc màn hình cơ sở dữ liệu đang mở và giải thích lỗi hoặc hướng dẫn thao tác cần làm."))
        items.append(SuggestionItem("Kiểm tra cổng kết nối máy chủ DB", "Kiểm tra kết nối cổng TCP tới máy chủ cơ sở dữ liệu và nhật ký lỗi liên quan."))
    elif any(k in proc for k in ("word", "excel", "powerpoint", "outlook")):
        app_label = {
            "word": "Word",
            "excel": "Excel",
            "powerpoint": "PowerPoint",
            "outlook": "Outlook",
        }
        nice = next((v for k, v in app_label.items() if k in proc), "Office")
        items.append(SuggestionItem(f"Giải thích nội dung {nice} này", f"Tóm tắt nội dung hoặc cảnh báo đang hiển thị trên cửa sổ {nice} này và gợi ý bước tiếp theo."))
        items.append(SuggestionItem(f"Kiểm tra bản quyền {nice}", "Kiểm tra trạng thái bản quyền Office for Mac trên máy và hướng dẫn xử lý nếu chưa kích hoạt."))
    elif any(k in proc for k in ("safari", "chrome", "edge", "firefox", "brave", "arc")):
        items.append(SuggestionItem("Giải thích trang đang mở", "Tóm tắt ngắn gọn nội dung chính hoặc thông báo trên trang web đang mở này."))
        items.append(SuggestionItem("Chẩn đoán lỗi tải trang web", "Kiểm tra phân giải DNS, cấu hình Proxy hệ thống và kết nối cổng web của trang đang mở."))
    elif "finder" in proc:
        items.append(SuggestionItem("Không mở được file / thư mục SMB", "Kiểm tra quyền truy cập, trạng thái khóa file hoặc kết nối SMB của đường dẫn đang mở trên Finder."))
    elif "system settings" in proc or "system preferences" in proc:
        items.append(SuggestionItem("Hướng dẫn thiết lập ở trang này", "Giải thích các tùy chọn quan trọng trên trang System Settings đang mở."))

    fallbacks = [
        SuggestionItem("Tóm tắt màn hình đang mở", "Tóm tắt ngắn gọn những gì đang hiển thị trên màn hình Mac hiện tại và chỉ ra điểm cần lưu ý nếu có."),
        SuggestionItem("Hướng dẫn thao tác tiếp theo", "Tôi nên bấm vào đâu hoặc làm gì tiếp theo trên cửa sổ đang mở này?"),
        SuggestionItem("Kiểm tra sức khỏe MacBook", "Kiểm tra nhanh tài nguyên máy (ổ đĩa, RAM), tiến trình treo và nhật ký lỗi ứng dụng gần đây trên Mac của tôi."),
    ]

    dedup: list[SuggestionItem] = []
    seen_labels: set[str] = {QUICK_ERROR_LABEL.lower()}
    for it in items + fallbacks:
        key = it.label.strip().lower()
        if key not in seen_labels and len(it.label.strip()) > 0:
            seen_labels.add(key)
            dedup.append(it)
        if len(dedup) >= limit:
            break
    return dedup


def build_ai_suggest_messages(snap: Snapshot, max_items: int = 3) -> list[dict[str, Any]]:
    target = snap.target_window
    proc = target.process_name if target else ""
    title = target.title if target else ""
    is_err = bool(snap.primary_error)
    text_excerpt = target.summary(900) if target else ""
    clip_excerpt = (snap.clipboard or "")[:300]

    sys_msg = (
        "Bạn tạo ĐÚNG 3 câu gợi ý hỏi nhanh (tin nhắn mẫu) tiếng Việt dựa trên thông tin cửa sổ macOS đang mở.\n"
        "- KHÔNG lặp lại nội dung 'Kiểm tra lỗi nhanh' (nút đó đã có sẵn riêng màu đỏ).\n"
        "- Chỉ dựa đúng vào ứng dụng, tiêu đề và chữ đọc được; TUYỆT ĐỐI KHÔNG bịa tên máy chủ, mã lỗi hay ứng dụng khác.\n"
        "- Mỗi gợi ý gồm: `label` (ngắn 4–8 từ để hiển thị trên nút bấm) và `prompt` (câu hỏi đầy đủ gửi AI khi bấm).\n"
        "- Chỉ trả về đúng mảng JSON hợp lệ, không giải thích gì thêm:\n"
        '[{"label":"...","prompt":"..."},{"label":"...","prompt":"..."},{"label":"...","prompt":"..."}]'
    )
    user_parts = [
        f"Ứng dụng macOS: {proc or 'không rõ'}",
        f"Tiêu đề cửa sổ: {title or 'không rõ'}",
        f"Có hộp thoại cảnh báo/lỗi: {'Có' if is_err else 'Không'}",
    ]
    if text_excerpt:
        user_parts.append(f"Nội dung đọc được:\n{text_excerpt}")
    if clip_excerpt:
        user_parts.append(f"Clipboard:\n{clip_excerpt}")
    user_parts.append(f"Hãy trả về đúng {max_items} gợi ý phù hợp nhất.")

    return [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": "\n".join(user_parts)},
    ]


def parse_ai_suggestions(raw_text: str, limit: int = 3) -> list[SuggestionItem]:
    if not raw_text:
        return []
    m = re.search(r"\[[\s\S]*\]", raw_text)
    if not m:
        return []
    try:
        arr = json.loads(m.group(0))
    except Exception:
        return []
    if not isinstance(arr, list):
        return []

    out: list[SuggestionItem] = []
    seen: set[str] = {QUICK_ERROR_LABEL.lower()}
    for item in arr:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        prompt = str(item.get("prompt") or label).strip()
        if not label or len(label) > 64:
            continue
        key = label.lower()
        if key in seen or "kiem tra loi nhanh" in key or "kiểm tra lỗi nhanh" in key:
            continue
        seen.add(key)
        out.append(SuggestionItem(label=label, prompt=prompt))
        if len(out) >= limit:
            break
    return out
