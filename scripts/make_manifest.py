"""Tạo/cập nhật file manifest.json cho thư mục cấu hình tập trung (HTTP/SMB)."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from screenhelper.central import build_manifest  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print("Cách dùng: python3 scripts/make_manifest.py <thư-mục-central>")
        return 1
    folder = Path(sys.argv[1]).expanduser().resolve()
    if not folder.is_dir():
        print(f"Không tìm thấy thư mục: {folder}")
        return 1
    manifest = build_manifest(folder)
    out = folder / "manifest.json"
    out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Đã ghi {out} ({len(manifest['files'])} file).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
