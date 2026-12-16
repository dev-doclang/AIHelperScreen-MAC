from __future__ import annotations

import json

import httpx

from screenhelper.brain.intent import IntentResult, Mode
from screenhelper.brain.prompts import build_messages, build_system_prompt, split_response_meta
from screenhelper.env.discovery import EnvProfile, OsInfo
from screenhelper.llm.client import LLMClient


def test_split_response_meta_handles_fenced_bare_and_streaming_partial():
    raw_fenced = (
        "### Nguyên nhân\nCổng SMB 445 bị chặn.\n"
        "```screenhelper-meta\n"
        '{"needs_it": true, "highlight": {"label": "Connect", "bbox": [10, 20, 120, 60]}, '
        '"steps": [{"title": "Mở Network", "detail": "Kiểm tra Wi-Fi", "open": "x-apple.systempreferences:com.apple.Network-Settings.extension", "bbox": null}]}'
        "\n```"
    )
    vis, meta = split_response_meta(raw_fenced)
    assert "screenhelper-meta" not in vis
    assert meta.needs_it is True
    assert meta.highlight_bbox == (10, 20, 120, 60)
    assert len(meta.steps) == 1

    # JSON trần không có code fence + lọc bỏ highlight chỉ vào nút OK vô nghĩa
    raw_bare = (
        "### Nguyên nhân\nTệp Excel đang mở bởi NguyenVanA.\n"
        '{"needs_it": false, "highlight": {"label": "Nút OK", "bbox": [100, 100, 200, 150]}, "steps": []}'
    )
    vis2, meta2 = split_response_meta(raw_bare)
    assert "needs_it" not in vis2
    assert meta2.highlight_bbox is None

    # Đang stream dở thẻ JSON ở cuối -> tự ẩn hoàn toàn
    partial = '### Nguyên nhân\nĐang kiểm tra...\n{"needs_it": tru'
    vis_partial, _ = split_response_meta(partial)
    assert vis_partial == "### Nguyên nhân\nĐang kiểm tra..."


def test_llm_client_resets_pre_tool_chatter_on_tool_round():
    round_num = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        round_num["n"] += 1
        if round_num["n"] == 1:
            sse = (
                'data: {"choices":[{"delta":{"content":"Có thể do chưa bật VPN..."}}]}\n\n'
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","type":"function","function":{"name":"network_check","arguments":"{\\"host\\":\\"filesrv01\\"}"}}]}}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)
        body = json.loads(request.content.decode("utf-8"))
        assert any(m.get("role") == "tool" for m in body["messages"])
        sse2 = (
            'data: {"choices":[{"delta":{"content":"### Nguyên nhân\\nCổng SMB 445 thông suốt, lỗi phân quyền thư mục."}}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse2)

    cli = LLMClient(
        base_url="http://mock-llm/v1",
        model="qwen3.5-9b",
        http_transport=httpx.MockTransport(handler),
    )
    tokens: list[str] = []
    resets: list[int] = []

    def on_reset() -> None:
        resets.append(1)
        tokens.clear()

    res = cli.chat_stream(
        messages=[{"role": "user", "content": "Kiểm tra lỗi SMB"}],
        tools=[{"type": "function", "function": {"name": "network_check", "parameters": {"type": "object"}}}],
        tool_executor=lambda _n, _a: '{"tcp_ports":{"445":{"open":true}}}',
        on_token=tokens.append,
        on_reset_stream=on_reset,
    )
    assert len(resets) == 1
    assert "VPN" not in res.text
    assert "Cổng SMB 445 thông suốt" in res.text
    assert len(res.diagnostics_log) == 1


def test_macos_system_prompt_uses_macos_conventions():
    env = EnvProfile(os=OsInfo(version="macos15", product_version="15.3", codename="Sequoia", chip="Apple M3"))
    sys_prompt = build_system_prompt(env)
    assert "macOS Sequoia 15.3" in sys_prompt
    assert "DiagnosticReports" in sys_prompt
    assert "⌘ + Option + Esc" in sys_prompt
    assert "x-apple.systempreferences:" in sys_prompt

    msgs = build_messages(IntentResult(mode=Mode.EXPLAIN_ERROR), env, snapshot=None, user_text="Kiểm tra giúp")
    assert msgs[0]["role"] == "system"
    assert msgs[-1]["role"] == "user"
