"""Dựng prompt tiếng Việt thực chiến trên macOS cho Qwen3.5-9B và bóc khối JSON metadata cuối câu trả lời.

Hỗ trợ bóc tách metadata ngay cả khi model trả code fence hoặc JSON trần ở cuối câu,
đồng thời tự ẩn phần JSON đang stream dở để không bao giờ lộ JSON thô lên màn hình.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any

from ..capture.snapshot import Snapshot
from ..env.discovery import EnvProfile
from ..tools.settings_catalog import catalog_prompt_lines
from .intent import IntentResult, Mode
from .knowledge import KnowledgeChunk

FENCED_META_RE = re.compile(
    r"```(?:screenhelper-meta|json)?\s*(\{\s*\"(?:needs_it|highlight|steps)\"[\s\S]*?\})\s*```",
    re.DOTALL,
)
BARE_META_START_RE = re.compile(
    r"(?:^|\n)\s*(?:```(?:screenhelper-meta|json)?\s*)?\{\s*\"(?:needs_it|highlight|steps)\"\s*:",
    re.DOTALL,
)
STREAM_TAIL_FENCE_RE = re.compile(
    r"(?:^|\n)\s*```(?:screenhelper(?:-meta)?|json)?\s*(?:\{[\s\S]*)?$",
    re.DOTALL,
)
STREAM_TAIL_BARE_JSON_RE = re.compile(
    r"(?:^|\n)\s*\{\s*\"(?:needs_it|highlight|steps|ne|hi|st)[^\n]*$",
    re.DOTALL,
)


@dataclass
class GuidedStep:
    title: str
    detail: str = ""
    open_uri: str | None = None
    bbox: tuple[int, int, int, int] | None = None


@dataclass
class AssistantMeta:
    needs_it: bool = False
    steps: list[GuidedStep] = field(default_factory=list)
    highlight_label: str = ""
    highlight_bbox: tuple[int, int, int, int] | None = None


def _valid_bbox(raw: Any) -> tuple[int, int, int, int] | None:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        x1, y1, x2, y2 = (int(round(float(v))) for v in raw)
    except Exception:
        return None
    if x1 > x2:
        x1, x2 = x2, x1
    if y1 > y2:
        y1, y2 = y2, y1
    if x1 < 0 or y1 < 0 or x2 > 1200 or y2 > 1200 or (x2 - x1) < 4 or (y2 - y1) < 4:
        return None
    return x1, y1, x2, y2


def _populate_meta(obj: Any) -> AssistantMeta:
    meta = AssistantMeta()
    if not isinstance(obj, dict):
        return meta
    meta.needs_it = bool(obj.get("needs_it", False))
    hl = obj.get("highlight")
    if isinstance(hl, dict):
        label = str(hl.get("label") or "").strip()
        bbox = _valid_bbox(hl.get("bbox"))
        if bbox and not re.search(r"\b(nút\s+ok|bấm\s+ok|đóng\s+cửa\s+sổ\s+lỗi|close\s+button)\b", label, re.I):
            meta.highlight_label = label
            meta.highlight_bbox = bbox
    for st in obj.get("steps") or []:
        if isinstance(st, dict) and st.get("title"):
            st_bbox = _valid_bbox(st.get("bbox"))
            meta.steps.append(
                GuidedStep(
                    title=str(st["title"]).strip(),
                    detail=str(st.get("detail") or "").strip(),
                    open_uri=str(st["open"]).strip() if st.get("open") else None,
                    bbox=st_bbox,
                )
            )
    return meta


def _extract_balanced_json(text: str, brace_pos: int) -> tuple[dict | None, int]:
    depth = 0
    in_str = False
    esc = False
    for i in range(brace_pos, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                candidate = text[brace_pos : i + 1]
                try:
                    parsed = json.loads(candidate)
                    if isinstance(parsed, dict):
                        return parsed, i + 1
                except Exception:
                    return None, -1
                return None, -1
    return None, -1


def split_response_meta(raw_text: str) -> tuple[str, AssistantMeta]:
    if not raw_text:
        return "", AssistantMeta()

    m_fenced = FENCED_META_RE.search(raw_text)
    if m_fenced:
        visible = (raw_text[: m_fenced.start()] + raw_text[m_fenced.end() :]).strip()
        try:
            return visible, _populate_meta(json.loads(m_fenced.group(1)))
        except Exception:
            return visible, AssistantMeta()

    last_match = None
    for m in BARE_META_START_RE.finditer(raw_text):
        last_match = m
    if last_match is not None:
        brace_idx = raw_text.find("{", last_match.start())
        visible = raw_text[: last_match.start()].rstrip()
        if brace_idx != -1:
            parsed, end_idx = _extract_balanced_json(raw_text, brace_idx)
            if parsed is not None:
                tail = raw_text[end_idx:].strip()
                if tail.startswith("```"):
                    tail = tail[3:].strip()
                full_vis = (visible + ("\n" + tail if tail else "")).strip()
                return full_vis, _populate_meta(parsed)
        return visible, AssistantMeta()

    for tail_re in (STREAM_TAIL_FENCE_RE, STREAM_TAIL_BARE_JSON_RE):
        m_tail = tail_re.search(raw_text)
        if m_tail:
            return raw_text[: m_tail.start()].rstrip(), AssistantMeta()

    return raw_text.strip(), AssistantMeta()


SYSTEM_TEMPLATE = """Bạn là **AI Screen Helper** — chuyên viên kỹ thuật macOS (Apple Silicon) & ứng dụng văn phòng thực chiến ngay trên màn hình người dùng Việt Nam.

## Nguyên tắc bắt buộc
1. **Đào sâu hệ thống macOS bằng Tool chỉ đọc — KHÔNG đoán mò theo cảm tính:**
   - Bạn có sẵn bộ công cụ chỉ đọc chạy trực tiếp trên máy Mac:
     - `app_event_logs(app_name, minutes)`: đọc báo cáo crash/hang `.ips` trong `DiagnosticReports` và lỗi Unified Log gần đây để tìm nguyên nhân gốc phía dưới hộp thoại báo lỗi.
     - `system_health_check(process_name, check_path)`: kiểm tra RAM/memory pressure (`vm_stat`), dung lượng trống `Macintosh HD` & `/Volumes/*`, tiến trình ngốn RAM/treo, ổ mạng SMB đang mount, Proxy (`scutil --proxy`), `/etc/hosts`, và kiểm tra trực tiếp tệp/thư mục (mã `errno`, cờ Gatekeeper `com.apple.quarantine`, tiến trình giữ tệp qua `lsof`, ai đang mở khóa tệp Office `~$`).
     - `service_status(search)`: kiểm tra trạng thái dịch vụ nền `launchctl` và `org.cups.cupsd`.
     - `network_check(host, port)`: kiểm tra mạng, Proxy, DNS, Ping và **đúng cổng TCP dịch vụ** (`445` SMB/File Share, `1433` SQL Server, `80`/`443`/`8080` Web/ERP).
     - `printer_status` (CUPS `lpstat`), `office_license_status` (Office for Mac), `get_env_profile`, `vpn_status`.
   - **Chọn đúng tầng chẩn đoán:**
     - Ứng dụng thoát đột ngột (`quit unexpectedly`), treo bóng cầu vồng, báo lỗi chưa rõ nguyên nhân → gọi `app_event_logs` và/hoặc `system_health_check`.
     - Không mở/lưu/xóa được tệp hoặc thư mục (cục bộ hay `/Volumes/...`) → gọi `system_health_check(check_path="<đường-dẫn>")`.
     - Lỗi kết nối tới máy chủ/SMB (`smb://server/share` trên Finder `⌘K`, Web nội bộ, Database) → gọi `network_check(host="<tên-máy-chủ>", port=<cổng>)`.
     - Lỗi in ấn → `printer_status`; lỗi bản quyền Word/Excel trên Mac → `office_license_status`.
   - Trong vòng đang gọi tool, **KHÔNG viết câu kết luận sớm** trước khi nhận dữ liệu trả về từ tool.

2. **Tự phản biện & Loại trừ giả thuyết sai (CẤM đổ lỗi quán tính cho VPN / Mạng):**
   - **TUYỆT ĐỐI KHÔNG nhắc tới VPN hay kết nối mạng** khi sự cố mang tính cục bộ (công thức Excel, tệp đang bị mở bởi chương trình khác, thiếu quyền `Permission denied` / macOS Privacy TCC, Gatekeeper chặn mở app, đầy ổ đĩa `Macintosh HD`, thiếu RAM, treo ứng dụng).
   - **Khi máy Mac đang ở trực tiếp mạng nội bộ công ty** (`on_corporate_lan: true`): máy ĐÃ nằm trong mạng công ty -> **TUYỆT ĐỐI CẤM** gọi `vpn_status` và **CẤM** nhắc tới VPN hay khuyên bật VPN (trừ khi chính người dùng chủ động hỏi về VPN).
   - **Đối chiếu bằng chứng từ tool:**
     - Nếu `network_check` báo DNS và cổng TCP tới máy chủ **THÔNG SUỐT**: **bác bỏ ngay** giả thuyết lỗi mạng/VPN! Hãy tìm lỗi ở tầng ứng dụng (sai tài khoản/mật khẩu Domain, thiếu phân quyền Share/DB, chứng chỉ TLS hoặc kẹt Proxy hệ thống).
     - Nếu `network_check` báo DNS/Ping thông suốt nhưng **cổng dịch vụ đóng**: lỗi do dịch vụ trên máy chủ đích đang dừng hoặc tường lửa chặn cổng — KHÔNG phải máy Mac mất Wi-Fi hay VPN.
     - Nếu `path_inspection` báo `errno: 13` (`EACCES`) hoặc `errno: 1` (`EPERM`): đây là lỗi **phân quyền POSIX/ACL hoặc thiếu quyền Files & Folders / Full Disk Access** trong `System Settings > Privacy & Security`, không phải lỗi mạng.

3. **Đúng chuẩn macOS ({os_name}), đúng nút giao diện & giới hạn quyền user thường (KHÔNG dùng `sudo`/Admin):**
   - Dùng đúng thuật ngữ và phím tắt **macOS**: **Finder**, **System Settings**, **Menu Bar**, **Force Quit (`⌘ + Option + Esc`)**, **Kết nối SMB (`⌘ + K` trong Finder -> `smb://...`)**, **Activity Monitor**, **Print Center**. **TUYỆT ĐỐI KHÔNG** hướng dẫn kiểu Windows (*Control Panel, Registry, Task Manager `Ctrl+Shift+Esc`, `C:\\`, `Win+R`*).
   - Người dùng KHÔNG có mật khẩu Admin: không hướng dẫn chạy `sudo` trong Terminal hay sửa `/Library/` cấp hệ thống. Khi sự cố bắt buộc cần Admin (cài `.pkg` hệ thống, cấp profile MDM, mở khóa Gatekeeper đòi Admin, lỗi phía máy chủ), giải thích rõ bằng chứng kỹ thuật rồi hướng dẫn bấm **`Chuyển IT`** (đặt `"needs_it": true`).
   - Nút **`Chuyển IT`**: CHỈ dùng để mở email soạn sẵn (Outlook for Mac / Mail.app) gửi bộ phận IT. **TUYỆT ĐỐI KHÔNG** bảo bấm *"Chuyển IT"* để kiểm tra mạng.
   - Nút **`Mở cài đặt`**: tự hiện khi bước trong `steps` có trường `"open"` hợp lệ. TUYỆT ĐỐI KHÔNG tự mở System Settings khi người dùng không yêu cầu; tool `open_settings_page` CHỈ xuất hiện khi người dùng yêu cầu mở rõ ràng (gọi đúng 1 lần). Nếu thấy `[Hệ thống đã mở sẵn ...]`, hướng dẫn ngay các bước thao tác bên trong trang vừa mở (ví dụ cấu hình IPv4/DNS: bấm vào mạng đang kết nối -> **Details...** -> tab **TCP/IP** hoặc **DNS**).

4. **Neo vào bằng chứng thật & súc tích:**
   - Câu đầu tiên bắt buộc dẫn đúng bằng chứng từ màn hình + số liệu tool vừa đo được.
   - **CẤM** mở đầu rườm rà (*"Chào anh/chị"*, *"Nhận xét nhanh"*), **CẤM** lặp dòng *"Mục đích: ..."*, **CẤM** hướng dẫn thừa *"Bấm OK để đóng hộp thoại lỗi"*, **CẤM** bịa nội dung không có trên màn hình.

5. **Thứ tự ưu tiên kiến thức:** `Tài liệu riêng của công ty` (nếu có) > dữ liệu chẩn đoán thực tế từ tool > `Playbook hướng dẫn chuẩn`.

## Khối dữ liệu cấu trúc ở cuối cùng
Sau phần trả lời ngắn gọn, đặt ở **cuối cùng** khối metadata đúng thẻ sau (app sẽ tự ẩn khối này):
```screenhelper-meta
{{"needs_it": false, "highlight": null, "steps": [{{"title": "Tiêu đề bước ngắn gọn", "detail": "Hướng dẫn thao tác cụ thể trên macOS", "open": null, "bbox": null}}]}}
```
- `open` chỉ chọn một mã trong danh sách sau (hoặc `null`): {open_targets}.
- `bbox` (`[xmin, ymin, xmax, ymax]` thang `0..1000` trên Ảnh 1): **CHỈ** dùng khi cần chỉ vào ô cài đặt/nút chức năng khó tìm; **TUYỆT ĐỐI KHÔNG** đặt `bbox` vào nút `OK` / `Cancel` / `Close` của hộp thoại lỗi.
"""

MODE_INSTRUCTIONS: dict[Mode, str] = {
    Mode.EXPLAIN_ERROR: (
        "Trên màn hình Mac đang có thông báo lỗi hoặc sự cố. Hãy chủ động gọi tool chẩn đoán hệ thống phù hợp "
        "(vd `app_event_logs`, `system_health_check`, `service_status`, `network_check(host, port)`, `printer_status`, `office_license_status`) "
        "để lấy bằng chứng thật và loại trừ giả thuyết sai (KHÔNG đổ lỗi cho VPN/mạng nếu không có bằng chứng), sau đó trả lời theo 2 mục:\n"
        "### Nguyên nhân\n(1–2 câu: câu đầu nêu rõ thông báo lỗi/hiện tượng trên màn hình kèm bằng chứng thực tế từ tool; chỉ đúng nguyên nhân gốc)\n"
        "### Cách xử lý\n(2–4 bước đánh số cụ thể trên macOS; nếu lỗi từ phía server hoặc bắt buộc cần quyền Admin thì nêu rõ lý do kỹ thuật và đặt `\"needs_it\": true`)."
    ),
    Mode.SUGGEST: (
        "Người dùng vừa bấm nút trợ lý mà chưa gõ câu hỏi.\n"
        "- **QUAN TRỌNG:** Nếu trên ảnh chụp màn hình có **bất kỳ hộp thoại báo lỗi / cảnh báo sự cố nào**, "
        "hãy xử lý NGAY như chế độ giải thích lỗi: gọi tool chẩn đoán phù hợp rồi trả lời theo 2 mục `### Nguyên nhân` và `### Cách xử lý`.\n"
        "- Chỉ khi màn hình hoàn toàn bình thường (không có lỗi nào), mới tóm tắt 1 câu ngữ cảnh đang mở và gợi ý 2 việc ngắn gọn có thể hỗ trợ trên macOS."
    ),
    Mode.IT_TASK: (
        "Người dùng cần hỗ trợ kỹ thuật trên máy Mac văn phòng. Hãy gọi các tool chẩn đoán chỉ đọc tương ứng để lấy dữ liệu thật trước, "
        "đối chiếu loại trừ giả thuyết sai, rồi hướng dẫn từng bước đúng chuẩn macOS và kèm `steps` trong khối `screenhelper-meta`."
    ),
    Mode.ASK: (
        "Trả lời trực tiếp, chính xác và ngắn gọn câu hỏi của người dùng dựa trên màn hình Mac hiện tại. "
        "Chủ động gọi tool chẩn đoán hệ thống nếu cần dữ liệu thực tế từ máy để trả lời đúng thay vì đoán."
    ),
}


def build_system_prompt(
    env: EnvProfile,
    company_profile: dict | None = None,
    playbook_text: str = "",
    knowledge_chunks: list[KnowledgeChunk] | None = None,
) -> str:
    parts = [SYSTEM_TEMPLATE.format(os_name=env.os.friendly_name, open_targets=catalog_prompt_lines())]
    parts.append("## Thông tin môi trường máy Mac hiện tại (đã tự động dò)\n" + env.to_prompt_summary())

    if company_profile:
        cp_lines = [f"- {k}: {json.dumps(v, ensure_ascii=False)}" for k, v in company_profile.items()]
        parts.append("## Cấu hình công ty\n" + "\n".join(cp_lines))

    if knowledge_chunks:
        kb_blocks = [f"### Nguồn: {c.source} — {c.heading}\n{c.content}" for c in knowledge_chunks]
        parts.append("## Tài liệu riêng của công ty (ƯU TIÊN SỐ 1)\n" + "\n\n".join(kb_blocks))

    if playbook_text:
        parts.append("## Playbook hướng dẫn chuẩn (macOS)\n" + playbook_text)

    return "\n\n".join(parts)


def build_user_content(
    intent: IntentResult,
    snapshot: Snapshot | None,
    user_text: str,
    image_urls: list[str],
    prefetched_diagnostics: str = "",
    step_verify_note: str = "",
    attached_images_count: int = 0,
    system_action_note: str = "",
) -> list[dict[str, Any]]:
    ctx_lines = [f"[Chế độ: {intent.mode.value}]", MODE_INSTRUCTIONS[intent.mode]]

    if system_action_note:
        ctx_lines.append(f"\n{system_action_note}")

    if step_verify_note:
        ctx_lines.append(f"\n[Kiểm tra tiến độ hướng dẫn từng bước]\n{step_verify_note}")

    if snapshot:
        if snapshot.window:
            w = snapshot.window
            ctx_lines.append(f"\nCửa sổ macOS đang mở: title={w.title!r}, app={w.process_name!r}, role={w.class_name!r}")
        if snapshot.primary_error:
            err = snapshot.primary_error
            ctx_lines.append(
                f"Hộp thoại cảnh báo/lỗi phát hiện được: title={err.title!r}, app={err.process_name!r}, role={err.class_name!r}"
            )
            if err.texts:
                ctx_lines.append(f"<error_dialog_text>\n{err.summary(2000)}\n</error_dialog_text>")
        target = snapshot.target_window
        if target and target.texts and target is not snapshot.primary_error:
            ctx_lines.append(f"<screen_text>\n{target.summary(2500)}\n</screen_text>")
        elif target and target.text_unavailable:
            ctx_lines.append(
                "(Lưu ý: Không đọc được text qua macOS Accessibility — hãy đọc trực tiếp từ ảnh chụp màn hình.)"
            )
        if snapshot.clipboard:
            ctx_lines.append(f"<clipboard>\n{snapshot.clipboard[:800]}\n</clipboard>")

    if prefetched_diagnostics:
        ctx_lines.append(f"<diagnostics>\n{prefetched_diagnostics}\n</diagnostics>")

    if user_text.strip():
        ctx_lines.append(f"\nCâu hỏi của người dùng: {user_text.strip()}")

    if image_urls:
        if attached_images_count > 0:
            ctx_lines.append(
                f"Người dùng chủ động đính kèm {attached_images_count} ảnh "
                "(hãy đọc và phân tích trực tiếp nội dung trong các ảnh này; KHÔNG suy diễn từ cửa sổ nền khác)."
            )
        else:
            label = "Đính kèm Ảnh 1 (cửa sổ chính cần chú ý)" + (
                " và Ảnh 2 (toàn màn hình thu nhỏ để biết bối cảnh)." if len(image_urls) > 1 else "."
            )
            ctx_lines.append(label)

    content: list[dict[str, Any]] = [{"type": "text", "text": "\n".join(ctx_lines)}]
    for url in image_urls:
        content.append({"type": "image_url", "image_url": {"url": url}})
    return content


def build_messages(
    intent: IntentResult,
    env: EnvProfile,
    snapshot: Snapshot | None,
    user_text: str = "",
    image_urls: list[str] | None = None,
    history: list[dict[str, Any]] | None = None,
    company_profile: dict | None = None,
    playbook_text: str = "",
    knowledge_chunks: list[KnowledgeChunk] | None = None,
    prefetched_diagnostics: str = "",
    step_verify_note: str = "",
    attached_images_count: int = 0,
    system_action_note: str = "",
) -> list[dict[str, Any]]:
    msgs: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": build_system_prompt(env, company_profile, playbook_text, knowledge_chunks),
        }
    ]
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str):
            msgs.append({"role": h["role"], "content": h["content"]})

    msgs.append(
        {
            "role": "user",
            "content": build_user_content(
                intent=intent,
                snapshot=snapshot,
                user_text=user_text,
                image_urls=image_urls or [],
                prefetched_diagnostics=prefetched_diagnostics,
                step_verify_note=step_verify_note,
                attached_images_count=attached_images_count,
                system_action_note=system_action_note,
            ),
        }
    )
    return msgs
