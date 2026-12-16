"""OpenAI-compatible streaming client cho Qwen3.5-9B local (vision + tool calling, không think)."""
from __future__ import annotations

import copy
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

log = logging.getLogger(__name__)

TOOL_CALL_LABELS = {
    "system_health_check": "Đang kiểm tra tài nguyên Mac, tiến trình & đường dẫn...",
    "app_event_logs": "Đang đọc nhật ký lỗi macOS & DiagnosticReports...",
    "service_status": "Đang kiểm tra trạng thái dịch vụ nền macOS (launchd)...",
    "get_env_profile": "Đang đọc cấu hình máy Mac...",
    "network_check": "Đang kiểm tra DNS & cổng kết nối dịch vụ...",
    "vpn_status": "Đang kiểm tra trạng thái VPN...",
    "printer_status": "Đang kiểm tra máy in CUPS & hàng đợi in...",
    "office_license_status": "Đang kiểm tra bản quyền Office for Mac...",
    "open_settings_page": "Đang mở trang System Settings...",
}


class LLMError(RuntimeError):
    """Lỗi đã được dịch sang thông báo thân thiện tiếng Việt."""


@dataclass
class ChatTurnResult:
    text: str = ""
    diagnostics_log: list[str] = field(default_factory=list)
    cancelled: bool = False
    elapsed_s: float = 0.0


def _friendly_http_error(exc: Exception, base_url: str) -> LLMError:
    if isinstance(exc, httpx.ConnectError):
        return LLMError(f"Không kết nối được tới máy chủ AI ({base_url}). Vui lòng kiểm tra mạng nội bộ hoặc cấu hình URL.")
    if isinstance(exc, httpx.TimeoutException):
        return LLMError("Máy chủ AI phản hồi quá thời gian chờ. Bạn hãy thử bấm lại sau ít giây.")
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code in (401, 403):
            return LLMError(f"Máy chủ AI từ chối xác thực (HTTP {code}). Vui lòng kiểm tra lại API Key.")
        if code == 404:
            return LLMError(f"Không tìm thấy đường dẫn API hoặc tên model trên máy chủ AI (HTTP 404 tại {base_url}).")
        if code in (429, 502, 503, 504):
            return LLMError(f"Máy chủ AI đang bận hoặc quá tải (HTTP {code}). Vui lòng thử lại sau vài giây.")
        body_preview = ""
        try:
            body_preview = exc.response.text[:240]
        except Exception:
            pass
        return LLMError(f"Máy chủ AI trả lỗi HTTP {code}: {body_preview}")
    return LLMError(f"Lỗi gọi máy chủ AI: {exc}")


class LLMClient:
    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        model: str = "qwen3.5-9b",
        timeout_s: float = 90.0,
        temperature: float = 0.15,
        max_tokens: int = 1500,
        tools_mode: str = "auto",  # auto | native | prefetch
        max_tool_rounds: int = 4,
        max_concurrent: int = 1,
        verify_tls: bool = True,
        extra_body: dict[str, Any] | None = None,
        http_transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout_s = timeout_s
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.tools_mode = tools_mode
        self.max_tool_rounds = max_tool_rounds
        self.verify_tls = verify_tls
        self.extra_body = extra_body or {}
        self._transport = http_transport
        self._sem = threading.Semaphore(max(1, int(max_concurrent)))
        self._tools_unsupported = False

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "text/event-stream, application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def _endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def _stream_once(
        self,
        client: httpx.Client,
        payload: dict[str, Any],
        on_token: Callable[[str], None] | None,
        cancel_event: threading.Event | None,
    ) -> tuple[str, list[dict[str, Any]]]:
        text_parts: list[str] = []
        tc_by_idx: dict[int, dict[str, Any]] = {}

        with client.stream("POST", self._endpoint(), headers=self._headers(), json=payload) as resp:
            if resp.status_code >= 400:
                resp.read()
                resp.raise_for_status()

            ctype = (resp.headers.get("content-type") or "").lower()
            if "text/event-stream" not in ctype:
                raw = resp.read()
                obj = json.loads(raw.decode("utf-8", errors="replace"))
                msg = ((obj.get("choices") or [{}])[0]).get("message") or {}
                txt = msg.get("content") or ""
                if txt and on_token:
                    on_token(txt)
                tcalls = msg.get("tool_calls") or []
                return txt, tcalls

            for line in resp.iter_lines():
                if cancel_event and cancel_event.is_set():
                    break
                if not line:
                    continue
                s = line.strip()
                if not s.startswith("data:"):
                    continue
                data_str = s[5:].strip()
                if not data_str or data_str == "[DONE]":
                    if data_str == "[DONE]":
                        break
                    continue
                try:
                    chunk = json.loads(data_str)
                except Exception:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                piece = delta.get("content")
                if piece:
                    text_parts.append(piece)
                    if on_token:
                        on_token(piece)
                for tc in delta.get("tool_calls") or []:
                    idx = int(tc.get("index", 0))
                    slot = tc_by_idx.setdefault(
                        idx,
                        {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                    )
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["function"]["name"] += fn["name"]
                    if fn.get("arguments"):
                        slot["function"]["arguments"] += fn["arguments"]

        ordered_tcs = [tc_by_idx[i] for i in sorted(tc_by_idx)]
        for n, item in enumerate(ordered_tcs):
            if not item.get("id"):
                item["id"] = f"call_{n}_{int(time.time() * 1000)}"
        return "".join(text_parts), ordered_tcs

    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_executor: Callable[[str, str], str] | None = None,
        on_token: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_reset_stream: Callable[[], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ChatTurnResult:
        t0 = time.perf_counter()
        if not self._sem.acquire(blocking=False):
            if on_status:
                on_status("Đang chờ lượt xử lý trước hoàn tất...")
            self._sem.acquire()

        try:
            if cancel_event and cancel_event.is_set():
                return ChatTurnResult(cancelled=True)

            work_msgs = copy.deepcopy(messages)
            use_tools = (
                bool(tools and tool_executor)
                and self.tools_mode in ("auto", "native")
                and not (self.tools_mode == "auto" and self._tools_unsupported)
            )
            diag_logs: list[str] = []
            final_text = ""
            last_pre_tool_text = ""

            timeout = httpx.Timeout(self.timeout_s, connect=min(15.0, self.timeout_s))
            with httpx.Client(timeout=timeout, verify=self.verify_tls, transport=self._transport) as client:
                max_rounds = (self.max_tool_rounds + 1) if use_tools else 1
                for rnd in range(max_rounds):
                    if cancel_event and cancel_event.is_set():
                        return ChatTurnResult(text=final_text or last_pre_tool_text, diagnostics_log=diag_logs, cancelled=True)

                    allow_tools_this_round = use_tools and (rnd < self.max_tool_rounds)
                    payload: dict[str, Any] = {
                        "model": self.model,
                        "messages": work_msgs,
                        "stream": True,
                        "temperature": self.temperature,
                        "max_tokens": self.max_tokens,
                    }
                    if allow_tools_this_round and tools:
                        payload["tools"] = tools
                        payload["tool_choice"] = "auto"
                    if self.extra_body:
                        payload.update(self.extra_body)

                    try:
                        txt, tool_calls = self._stream_once(client, payload, on_token, cancel_event)
                    except httpx.HTTPStatusError as e:
                        if (
                            rnd == 0
                            and allow_tools_this_round
                            and self.tools_mode == "auto"
                            and e.response.status_code in (400, 422, 501)
                        ):
                            log.warning("Server không nhận tham số tools (HTTP %d), chuyển sang chế độ không tool_calls", e.response.status_code)
                            self._tools_unsupported = True
                            use_tools = False
                            payload.pop("tools", None)
                            payload.pop("tool_choice", None)
                            txt, tool_calls = self._stream_once(client, payload, on_token, cancel_event)
                        else:
                            raise _friendly_http_error(e, self.base_url) from e
                    except Exception as e:
                        raise _friendly_http_error(e, self.base_url) from e

                    if not tool_calls or not allow_tools_this_round or not tool_executor:
                        if txt:
                            final_text = (final_text + "\n" + txt).strip() if final_text else txt
                        elif not final_text and last_pre_tool_text:
                            final_text = last_pre_tool_text
                        break

                    # Vòng trung gian có gọi tool: xóa câu đoán sớm trước khi có kết quả tool
                    if txt:
                        last_pre_tool_text = txt.strip()
                        if on_reset_stream:
                            on_reset_stream()
                    final_text = ""

                    work_msgs.append(
                        {
                            "role": "assistant",
                            "content": txt or None,
                            "tool_calls": tool_calls,
                        }
                    )
                    for tc in tool_calls:
                        fn_name = (tc.get("function") or {}).get("name") or ""
                        fn_args = (tc.get("function") or {}).get("arguments") or "{}"
                        if on_status:
                            on_status(TOOL_CALL_LABELS.get(fn_name, f"Đang kiểm tra ({fn_name})..."))
                        out_str = tool_executor(fn_name, fn_args)
                        diag_logs.append(f"[{fn_name}] {out_str}")
                        work_msgs.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "name": fn_name,
                                "content": out_str,
                            }
                        )
                    if on_status:
                        on_status("Đang đối chiếu kết quả chẩn đoán...")

            return ChatTurnResult(
                text=final_text or last_pre_tool_text,
                diagnostics_log=diag_logs,
                cancelled=bool(cancel_event and cancel_event.is_set()),
                elapsed_s=round(time.perf_counter() - t0, 2),
            )
        finally:
            self._sem.release()
