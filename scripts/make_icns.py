"""Sinh biểu tượng macOS chuẩn Retina ``assets/AppIcon.icns`` từ hàm vẽ vector Obsidian Squircle của ứng dụng."""
from __future__ import annotations

import io
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from screenhelper.ui.icons import make_app_icon  # noqa: E402


def _render_png_image(px_size: int) -> Image.Image:
    icon = make_app_icon(px_size)
    pix = icon.pixmap(px_size, px_size)
    qbuf = QBuffer()
    qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
    pix.save(qbuf, "PNG")
    raw = bytes(qbuf.data())
    qbuf.close()
    return Image.open(io.BytesIO(raw)).convert("RGBA")


def main() -> int:
    _app = QApplication.instance() or QApplication([])
    assets_dir = ROOT / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    out_icns = assets_dir / "AppIcon.icns"

    iconset = assets_dir / "AppIcon.iconset"
    shutil.rmtree(iconset, ignore_errors=True)
    iconset.mkdir(parents=True, exist_ok=True)

    # Bộ kích thước chuẩn Apple Iconset (16..512 @1x và @2x = 1024px)
    specs = [
        (16, "icon_16x16.png"),
        (32, "icon_16x16@2x.png"),
        (32, "icon_32x32.png"),
        (64, "icon_32x32@2x.png"),
        (128, "icon_128x128.png"),
        (256, "icon_128x128@2x.png"),
        (256, "icon_256x256.png"),
        (512, "icon_256x256@2x.png"),
        (512, "icon_512x512.png"),
        (1024, "icon_512x512@2x.png"),
    ]
    base_1024 = _render_png_image(1024)
    for px, fname in specs:
        img = base_1024 if px == 1024 else base_1024.resize((px, px), Image.LANCZOS)
        img.save(iconset / fname, format="PNG")

    if sys.platform == "darwin" and Path("/usr/bin/iconutil").is_file():
        cp = subprocess.run(
            ["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", str(out_icns)],
            capture_output=True,
            text=True,
        )
        shutil.rmtree(iconset, ignore_errors=True)
        if cp.returncode == 0 and out_icns.is_file():
            print(f"Đã tạo icon macOS bằng iconutil: {out_icns} ({out_icns.stat().st_size} bytes)")
            return 0

    # Fallback đa nền tảng qua Pillow ICNS plugin
    base_1024.save(out_icns, format="ICNS")
    shutil.rmtree(iconset, ignore_errors=True)
    print(f"Đã tạo icon macOS (Pillow ICNS): {out_icns} ({out_icns.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
