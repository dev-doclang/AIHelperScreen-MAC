#!/usr/bin/env bash
# Cài đặt nhanh AI Screen Helper trên MacBook nhân viên bằng 1 lệnh Terminal (không cần Admin,
# không bị Gatekeeper trên macOS 15+ chặn vì tải trực tiếp qua curl không gắn cờ quarantine):
#
#   curl -fsSL http://192.168.10.65:7020/updates/mac/install.sh | bash
set -euo pipefail

FEED_URL="${SCREENHELPER_FEED_URL:-__DEFAULT_FEED_URL__}"
if [[ "$FEED_URL" == "__DEFAULT_"* ]]; then
    FEED_URL="http://192.168.10.65:7020/updates/mac"
fi
FEED_URL="${FEED_URL%/}"

if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "Script này chỉ dành cho máy Mac."
    exit 1
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "=== Đang tải thông tin phiên bản từ ${FEED_URL}/version.json ==="
curl -fsSL "${FEED_URL}/version.json" -o "$TMP_DIR/version.json"

PKG_NAME="$(/usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["package"])' "$TMP_DIR/version.json" 2>/dev/null || \
    sed -n 's/.*"package"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$TMP_DIR/version.json" | head -n 1)"
EXPECTED_SHA="$(/usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("sha256",""))' "$TMP_DIR/version.json" 2>/dev/null || \
    sed -n 's/.*"sha256"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$TMP_DIR/version.json" | head -n 1)"
VER="$(/usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("version",""))' "$TMP_DIR/version.json" 2>/dev/null || \
    sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$TMP_DIR/version.json" | head -n 1)"

if [[ -z "$PKG_NAME" ]]; then
    echo "Lỗi: version.json không hợp lệ."
    exit 1
fi

echo "=== Đang tải gói AI Screen Helper v${VER} (${PKG_NAME}) ==="
curl -fL --progress-bar "${FEED_URL}/${PKG_NAME}" -o "$TMP_DIR/pkg.zip"

if [[ -n "$EXPECTED_SHA" ]]; then
    ACTUAL_SHA="$(shasum -a 256 "$TMP_DIR/pkg.zip" | awk '{print tolower($1)}')"
    if [[ "$ACTUAL_SHA" != "$(echo "$EXPECTED_SHA" | tr '[:upper:]' '[:lower:]')" ]]; then
        echo "Lỗi: Mã kiểm tra SHA-256 không khớp!"
        exit 1
    fi
fi

mkdir -p "$TMP_DIR/extracted"
/usr/bin/ditto -x -k "$TMP_DIR/pkg.zip" "$TMP_DIR/extracted"

SRC_APP="$TMP_DIR/extracted/AI Screen Helper.app"
if [[ ! -d "$SRC_APP" ]]; then
    echo "Lỗi: Không tìm thấy 'AI Screen Helper.app' trong gói tải về."
    exit 1
fi

DEST_DIR="${HOME}/Applications"
if [[ -w "/Applications" ]]; then
    DEST_DIR="/Applications"
fi
mkdir -p "$DEST_DIR"
DEST_APP="${DEST_DIR}/AI Screen Helper.app"

echo "=== Đang cài đặt vào ${DEST_APP} ==="
pkill -x "AIScreenHelper" 2>/dev/null || true
sleep 0.3
rm -rf "$DEST_APP"
/usr/bin/ditto "$SRC_APP" "$DEST_APP"
/usr/bin/xattr -dr com.apple.quarantine "$DEST_APP" 2>/dev/null || true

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

echo "=== Hoàn tất cài đặt AI Screen Helper v${VER}! Đang khởi chạy... ==="
/usr/bin/open -n "$DEST_APP"
