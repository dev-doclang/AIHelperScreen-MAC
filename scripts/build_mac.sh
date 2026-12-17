#!/usr/bin/env bash
# Đóng gói trọn bộ AI Screen Helper cho macOS 14+ (Apple Silicon arm64):
#   1. Tạo/cập nhật môi trường ảo .venv và sinh AppIcon.icns
#   2. Build "AI Screen Helper.app" bằng PyInstaller
#   3. Nhúng config.yaml + app_version.txt vào Contents/Resources (hỗ trợ --lock-local-settings)
#   4. Ký codesign bằng chứng chỉ "AIScreenHelper Internal" (hoặc tự fallback sang ad-hoc '-')
#   5. Kiểm tra runtime (--self-test) & chữ ký
#   6. Xuất release/AIScreenHelper-macOS-arm64.zip, release/AIScreenHelper-Setup.dmg, release/version.json và release/install.sh
#
# Ví dụ chạy trên máy Mac của IT:
#   bash scripts/build_mac.sh --version 0.1.0 --config ~/Library/Application\ Support/AIScreenHelper/config.yaml --lock-local-settings --update-url https://updatemac.doclang.io.vn/
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VERSION="0.1.0"
CONFIG_PATH=""
LOCK_SETTINGS=0
OVERWRITE_CFG=0
UPDATE_URL=""
UPDATE_USER=""
UPDATE_PASSWORD=""
RELEASE_NOTES=""
CERT_NAME="AIScreenHelper Internal"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --version) VERSION="$2"; shift 2 ;;
        --config) CONFIG_PATH="$2"; shift 2 ;;
        --lock-local-settings) LOCK_SETTINGS=1; shift ;;
        --overwrite-user-config) OVERWRITE_CFG=1; shift ;;
        --update-url) UPDATE_URL="$2"; shift 2 ;;
        --update-user) UPDATE_USER="$2"; shift 2 ;;
        --update-password) UPDATE_PASSWORD="$2"; shift 2 ;;
        --notes) RELEASE_NOTES="$2"; shift 2 ;;
        --cert) CERT_NAME="$2"; shift 2 ;;
        *) echo "Tham số không rõ: $1"; exit 1 ;;
    esac
done

if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "Lỗi: scripts/build_mac.sh phải được chạy trực tiếp trên máy Mac (Apple Silicon)."
    exit 1
fi
if [[ "$(uname -m)" != "arm64" ]]; then
    echo "Cảnh báo: Đang chạy trên kiến trúc $(uname -m) thay vì arm64 (Apple Silicon)."
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"
if [[ ! -x ".venv/bin/python" ]]; then
    echo "=== [0/6] Khởi tạo môi trường ảo .venv ==="
    "$PYTHON_BIN" -m venv .venv
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install -r requirements.txt
fi

echo "=== [1/6] Sinh biểu tượng Retina assets/AppIcon.icns ==="
.venv/bin/python scripts/make_icns.py

echo "=== [2/6] Đóng gói AI Screen Helper.app (PyInstaller arm64) ==="
rm -rf build "dist/AI Screen Helper.app" "dist/AIScreenHelper"
.venv/bin/pyinstaller --noconfirm --clean build_mac.spec

APP_BUNDLE="$ROOT/dist/AI Screen Helper.app"
if [[ ! -d "$APP_BUNDLE" ]]; then
    echo "Lỗi: Không tìm thấy $APP_BUNDLE sau khi chạy PyInstaller."
    exit 1
fi

echo "=== [3/6] Nhúng cấu hình kết nối & phiên bản v${VERSION} vào .app ==="
EMBED_ARGS=(embed --app "$APP_BUNDLE" --version "$VERSION")
if [[ -n "$CONFIG_PATH" ]]; then
    EMBED_ARGS+=(--config "$CONFIG_PATH")
fi
if [[ "$LOCK_SETTINGS" -eq 1 ]]; then
    EMBED_ARGS+=(--lock-local-settings)
fi
if [[ -n "$UPDATE_URL" ]]; then
    EMBED_ARGS+=(--update-url "$UPDATE_URL")
fi
if [[ -n "$UPDATE_USER" ]]; then
    EMBED_ARGS+=(--update-user "$UPDATE_USER")
fi
if [[ -n "$UPDATE_PASSWORD" ]]; then
    EMBED_ARGS+=(--update-password "$UPDATE_PASSWORD")
fi
.venv/bin/python scripts/embed_mac_config.py "${EMBED_ARGS[@]}"

echo "=== [4/6] Ký mã ứng dụng (codesign) ==="
xattr -cr "$APP_BUNDLE" 2>/dev/null || true
SIGN_ID="-"
if security find-identity -v -p codesigning 2>/dev/null | grep -Fq "\"$CERT_NAME\""; then
    SIGN_ID="$CERT_NAME"
    echo "-> Sử dụng chứng chỉ nội bộ cố định: '$SIGN_ID' (bảo toàn quyền TCC khi auto-update)"
else
    echo "-> Chưa tạo chứng chỉ '$CERT_NAME', tự chuyển sang ký ad-hoc ('-')."
    echo "   (Gợi ý: chạy 'bash scripts/create_signing_cert.sh' 1 lần để giữ quyền TCC khi cập nhật)"
fi

codesign --force --deep --sign "$SIGN_ID" --entitlements "$ROOT/installer/entitlements.plist" "$APP_BUNDLE"
codesign --verify --deep --strict "$APP_BUNDLE"

echo "=== [5/6] Kiểm tra runtime (--self-test) ==="
"$APP_BUNDLE/Contents/MacOS/AIScreenHelper" --self-test
echo "Kiểm tra runtime (_ssl, httpx, PySide6, PyObjC, ScreenCaptureKit) thành công (ExitCode=0)!"

echo "=== [6/6] Tạo gói phát hành (.zip auto-update + .dmg cài đặt + version.json) ==="
mkdir -p "$ROOT/release"
OUT_ZIP="$ROOT/release/AIScreenHelper-macOS-arm64.zip"
OUT_DMG="$ROOT/release/AIScreenHelper-Setup.dmg"
OUT_JSON="$ROOT/release/version.json"

rm -f "$OUT_ZIP" "$OUT_DMG" "$OUT_JSON"

# Gói .zip bằng ditto để giữ nguyên 100% symlink Frameworks và chữ ký codesign cho auto-updater
ditto -c -k --sequesterRsrc --keepParent "$APP_BUNDLE" "$OUT_ZIP"

VJSON_ARGS=(version-json --zip "$OUT_ZIP" --out "$OUT_JSON" --version "$VERSION")
if [[ -n "$RELEASE_NOTES" ]]; then
    VJSON_ARGS+=(--notes "$RELEASE_NOTES")
fi
if [[ "$OVERWRITE_CFG" -eq 1 ]]; then
    VJSON_ARGS+=(--overwrite-config)
fi
.venv/bin/python scripts/embed_mac_config.py "${VJSON_ARGS[@]}"

# Dựng thư mục staging cho bộ cài .dmg (kèm lối tắt cài vào ~/Applications không cần Admin)
DMG_STAGE="$(mktemp -d)"
trap 'rm -rf "$DMG_STAGE"' EXIT
ditto "$APP_BUNDLE" "$DMG_STAGE/AI Screen Helper.app"

cat > "$DMG_STAGE/Cài đặt AI Screen Helper.command" <<'INSTALL_EOF'
#!/bin/bash
set -euo pipefail
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="AI Screen Helper.app"
DEST_DIR="${HOME}/Applications"
if [[ -w "/Applications" ]]; then
    DEST_DIR="/Applications"
fi
mkdir -p "$DEST_DIR"
DEST_APP="${DEST_DIR}/${APP_NAME}"

echo "Đang cài đặt AI Screen Helper vào ${DEST_APP} (không cần quyền Admin)..."
pkill -x "AIScreenHelper" 2>/dev/null || true
sleep 0.3
rm -rf "$DEST_APP"
ditto "${SRC_DIR}/${APP_NAME}" "$DEST_APP"
xattr -dr com.apple.quarantine "$DEST_APP" 2>/dev/null || true

# Bật tự khởi động khi đăng nhập qua LaunchAgent cá nhân
LA_DIR="${HOME}/Library/LaunchAgents"
mkdir -p "$LA_DIR"
cat > "${LA_DIR}/vn.anhkhuewatch.aiscreenhelper.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>vn.anhkhuewatch.aiscreenhelper</string>
    <key>ProgramArguments</key>
    <array>
        <string>${DEST_APP}/Contents/MacOS/AIScreenHelper</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>ProcessType</key>
    <string>Interactive</string>
</dict>
</plist>
PLIST

echo "Hoàn tất! Đang mở AI Screen Helper..."
open -n "$DEST_APP"
INSTALL_EOF
chmod +x "$DMG_STAGE/Cài đặt AI Screen Helper.command"

hdiutil create -volname "AI Screen Helper" -srcfolder "$DMG_STAGE" -ov -format UDZO "$OUT_DMG" >/dev/null

# Chép kèm script cài nhanh 1 lệnh curl vào release/install.sh
cp "$ROOT/scripts/install_remote.sh" "$ROOT/release/install.sh"
if [[ -n "$UPDATE_URL" ]]; then
    sed -i '' "s|__DEFAULT_FEED_URL__|${UPDATE_URL%/}|g" "$ROOT/release/install.sh"
else
    sed -i '' "s|__DEFAULT_FEED_URL__|https://updatemac.doclang.io.vn|g" "$ROOT/release/install.sh"
fi
chmod +x "$ROOT/release/install.sh"

echo ""
echo "=================================================================="
echo "HOÀN TẤT ĐÓNG GÓI AI SCREEN HELPER CHO MACOS (v${VERSION}):"
echo "  - Bộ cài .dmg  : $OUT_DMG"
echo "  - Gói update   : $OUT_ZIP"
echo "  - Metadata     : $OUT_JSON"
echo "  - Cài 1 lệnh   : $ROOT/release/install.sh"
echo "=================================================================="
