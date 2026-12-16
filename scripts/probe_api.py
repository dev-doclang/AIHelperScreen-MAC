"""Kiểm tra nhanh máy chủ Qwen3.5-9B từ máy Mac: (1) Text + Streaming, (2) Vision RAM PNG, (3) Tool calling, (4) Fast model."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from screenhelper.capture.screen import to_data_url  # noqa: E402
from screenhelper.config import load_config  # noqa: E402
from screenhelper.llm.client import LLMClient, LLMError  # noqa: E402


def _make_ram_error_image() -> str:
    img = Image.new("RGB", (520, 180), color=(245, 245, 245))
    draw = ImageDraw.Draw(img)
    draw.rectangle([4, 4, 515, 38], fill=(190, 35, 35))
    draw.text((16, 12), "Finder SMB Error", fill=(255, 255, 255))
    draw.text((24, 65), "There was a problem connecting to server. Code: 0x00000709", fill=(20, 20, 20))
    draw.rectangle([210, 125, 310, 158], outline=(80, 80, 80), width=2)
    draw.text((250, 134), "OK", fill=(20, 20, 20))
    url = to_data_url(img, "PNG")
    img.close()
    return url


def main() -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser(description="Probe OpenAI-compatible Qwen3.5-9B server")
    ap.add_argument("--url", default=cfg.llm["base_url"])
    ap.add_argument("--key", default=cfg.llm["api_key"])
    ap.add_argument("--model", default=cfg.llm["model"])
    args = ap.parse_args()

    print("=== Kiểm tra máy chủ AI (macOS Client) ===")
    print(f"URL  : {args.url}")
    print(f"Model: {args.model}")

    client = LLMClient(
        base_url=args.url,
        api_key=args.key,
        model=args.model,
        timeout_s=45,
        max_tokens=250,
        tools_mode="native",
    )

    first_tok_at: list[float] = []
    t0 = time.perf_counter()
    try:
        res1 = client.chat_stream(
            messages=[{"role": "user", "content": "Trả lời đúng 1 câu tiếng Việt ngắn: Xin chào, bạn sẵn sàng chưa?"}],
            on_token=lambda _t: first_tok_at.append(time.perf_counter()) if not first_tok_at else None,
        )
        ttft = (first_tok_at[0] - t0) if first_tok_at else res1.elapsed_s
        print(f"[1/4] Text + Streaming : OK (TTFT={ttft:.2f}s, tổng={res1.elapsed_s:.2f}s) -> {res1.text.strip()[:120]}")
    except LLMError as e:
        print(f"[1/4] Text + Streaming : THẤT BẠI -> {e}")
        return 1

    data_url = _make_ram_error_image()
    try:
        res2 = client.chat_stream(
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Đọc mã lỗi hex trên ảnh này và chỉ nêu mã lỗi."},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ]
        )
        ok_code = "0x00000709" in res2.text.lower()
        print(f"[2/4] Vision (RAM PNG) : {'OK' if ok_code else 'CẢNH BÁO'} ({res2.elapsed_s:.2f}s) -> {res2.text.strip()[:120]}")
    except LLMError as e:
        print(f"[2/4] Vision (RAM PNG) : THẤT BẠI -> {e}")

    dummy_tools = [
        {
            "type": "function",
            "function": {
                "name": "printer_status",
                "description": "Kiểm tra trạng thái máy in CUPS trên máy Mac",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    called = {"v": False}

    def exec_dummy(_name: str, _a: str) -> str:
        called["v"] = True
        return '{"cups_scheduler":"running","default_printer":"HP_Floor2","printers":[]}'

    try:
        res3 = client.chat_stream(
            messages=[{"role": "user", "content": "Hãy gọi tool printer_status để kiểm tra máy in giúp tôi."}],
            tools=dummy_tools,
            tool_executor=exec_dummy,
        )
        print(f"[3/4] Tool calling     : {'OK' if called['v'] else 'FALLBACK'} ({res3.elapsed_s:.2f}s)")
    except LLMError as e:
        print(f"[3/4] Tool calling     : KHÔNG HỖ TRỢ ({e})")

    fp = cfg.fast_llm_params()
    if cfg.llm.get("fast_model") or cfg.llm.get("fast_base_url"):
        fcli = LLMClient(
            base_url=fp["base_url"],
            api_key=fp["api_key"],
            model=fp["model"],
            timeout_s=fp["timeout_s"],
            max_tokens=80,
            tools_mode="prefetch",
        )
        try:
            res4 = fcli.chat_stream(messages=[{"role": "user", "content": "Trả lời ngắn 1 câu: OK nhanh."}])
            print(f"[4/4] Fast model ({fp['model']}) : OK ({res4.elapsed_s:.2f}s) -> {res4.text.strip()[:80]}")
        except LLMError as e:
            print(f"[4/4] Fast model ({fp['model']}) : THẤT BẠI -> {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
