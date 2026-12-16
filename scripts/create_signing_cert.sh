#!/usr/bin/env bash
# Tạo chứng chỉ Code Signing tự ký nội bộ "AIScreenHelper Internal" trên máy Mac dùng để build.
# Chỉ cần chạy 1 lần duy nhất. Chứng chỉ giúp giữ nguyên quyền Screen Recording & Accessibility
# trên máy nhân viên sau mỗi lần tự động cập nhật (không bị macOS xóa quyền TCC như ký ad-hoc).
set -euo pipefail

CERT_NAME="${1:-AIScreenHelper Internal}"
KEYCHAIN="${HOME}/Library/Keychains/login.keychain-db"

if security find-identity -v -p codesigning "$KEYCHAIN" 2>/dev/null | grep -Fq "\"$CERT_NAME\""; then
    echo "Chứng chỉ '$CERT_NAME' đã có sẵn trong Login Keychain."
    exit 0
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

cat > "$TMP_DIR/cert.cnf" <<EOF
[ req ]
distinguished_name = req_dn
x509_extensions = codesign_ext
prompt = no

[ req_dn ]
CN = ${CERT_NAME}
O = Anh Khue Watch IT
OU = Internal Mac Deployment

[ codesign_ext ]
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
basicConstraints = critical, CA:FALSE
EOF

echo "=== Đang tạo chứng chỉ Code Signing tự ký: $CERT_NAME (hiệu lực 10 năm) ==="
openssl req -x509 -newkey rsa:2048 -nodes \
    -keyout "$TMP_DIR/key.pem" \
    -out "$TMP_DIR/cert.pem" \
    -days 3650 \
    -config "$TMP_DIR/cert.cnf" >/dev/null 2>&1

P12_PASS="aiscreenhelper-temp-import"
openssl pkcs12 -export \
    -inkey "$TMP_DIR/key.pem" \
    -in "$TMP_DIR/cert.pem" \
    -out "$TMP_DIR/codesign.p12" \
    -name "$CERT_NAME" \
    -passout "pass:${P12_PASS}" \
    -legacy >/dev/null 2>&1 || \
openssl pkcs12 -export \
    -inkey "$TMP_DIR/key.pem" \
    -in "$TMP_DIR/cert.pem" \
    -out "$TMP_DIR/codesign.p12" \
    -name "$CERT_NAME" \
    -passout "pass:${P12_PASS}" >/dev/null 2>&1

security import "$TMP_DIR/codesign.p12" -k "$KEYCHAIN" -P "$P12_PASS" -T /usr/bin/codesign
security add-trusted-cert -d -r trustRoot -k "$KEYCHAIN" "$TMP_DIR/cert.pem" || true

BACKUP_P12="${HOME}/Desktop/AIScreenHelper-Internal-Signing-Backup.p12"
cp "$TMP_DIR/codesign.p12" "$BACKUP_P12"
chmod 600 "$BACKUP_P12"

echo "Hoàn tất! Đã nạp chứng chỉ '$CERT_NAME' vào Login Keychain."
echo "Bản sao lưu chứng chỉ đã xuất tại: $BACKUP_P12 (mật khẩu mặc định: $P12_PASS — hãy cất giữ cẩn thận và xóa khỏi Desktop)."
