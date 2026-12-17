# AI Screen Helper — Bản macOS (Apple Silicon, macOS 14+)

Trợ lý kỹ thuật nổi trên màn hình MacBook dành cho nhân viên văn phòng (không cần quyền Admin / `sudo`), đồng bộ đầy đủ tính năng với bản Windows `v0.3.3`:

- **Obsidian Squircle HUD 60 FPS (`46×46`) + Menu Bar Icon + Phím tắt `⌘⇧Space`:** nổi trên mọi Space / ứng dụng toàn màn hình, tự loại trừ khỏi ảnh chụp màn hình (`NSWindowSharingNone` + `SCContentFilter`).
- **Chụp màn hình 100% trong RAM (`ScreenCaptureKit`):** không bao giờ ghi tệp ảnh ra ổ đĩa; hỗ trợ dán ảnh `⌘V`, chọn tệp hoặc kéo-thả trực tiếp vào khung chat.
- **Đọc ngữ cảnh cửa sổ & hộp thoại lỗi (`AXUIElement` Accessibility + Quartz):** tự nhận diện `AXSheet`, `AXDialog`, `AXSystemDialog`, theo dõi chuyển ứng dụng qua `NSWorkspace` và tự xóa ngữ cảnh cũ để chống lẫn thông tin.
- **8 Tool chẩn đoán macOS chỉ đọc (không `sudo`) + Khử thiên kiến VPN:** `system_health_check` (`vm_stat`, dung lượng ổ đĩa, `lsof`, cờ `com.apple.quarantine`, khóa `~$` Office), `app_event_logs` (`DiagnosticReports` `.ips` + Unified Log), `service_status` (`launchctl` + CUPS), `network_check` (`scutil --dns/--proxy`, đa cổng TCP), `printer_status` (`lpstat`), `office_license_status`, `vpn_status` (`scutil --nc list`), `get_env_profile` + 34 trang `System Settings` (`x-apple.systempreferences:`).
- **Chuyển IT:** mở thẳng bản nháp trong **Microsoft Outlook for Mac** (AppleScript an toàn qua biến môi trường) hoặc **Mail.app** (`mailto:`) tới `helpdesk@anhkhuewatch.com.vn` kèm sao chép Clipboard.
- **Tự động cập nhật qua Internet từ `https://updatemac.doclang.io.vn/` (Cloudflare Tunnel, dự phòng LAN `http://192.168.10.65:7020/updates/mac/`):** kiểm tra SHA-256, giải nén bằng `ditto` bảo toàn chữ ký `codesign` và quyền TCC.

---

## 1. Build & Đóng gói trên máy Mac Apple Silicon của IT

Yêu cầu trên máy Mac dùng để build: **macOS 14+ (M1/M2/M3/M4)** và **Python 3.11+**.

### Bước 1 (chỉ làm 1 lần): Tạo chứng chỉ tự ký nội bộ để giữ quyền TCC khi auto-update
```bash
bash scripts/create_signing_cert.sh
```
*(Script tự tạo chứng chỉ Code Signing `"AIScreenHelper Internal"` trong Login Keychain và lưu 1 file `.p12` backup ra Desktop để bạn cất giữ).*

### Bước 2: Đóng gói `.app`, `.dmg`, `.zip` và `version.json`
Chuẩn bị 1 file `my_config.yaml` có sẵn `llm.base_url` và `llm.api_key` thật, sau đó chạy:
```bash
bash scripts/build_mac.sh \
  --version 0.1.0 \
  --config /path/to/my_config.yaml \
  --lock-local-settings \
  --update-url https://updatemac.doclang.io.vn/ \
  --update-user akw \
  --update-password "<mat-khau-tai-update>"
```
Đầu ra trong `release/`:
- `AIScreenHelper-Setup.dmg`: bộ cài hình ảnh đĩa (bên trong có `AI Screen Helper.app` và `Cài đặt AI Screen Helper.command`).
- `AIScreenHelper-macOS-arm64.zip` + `version.json` + `install.sh`: chép 3 tệp này vào ổ mạng **`\\192.168.10.65\aiscreenhelper-updates-mac`** (shortcut **`AIScreenHelper Updates Mac`** trên Windows, tương ứng `/home/thanh/Documents/Project/aiscreenhelper-update/public/updates-mac/` trên server).

---

## 2. Cài đặt trên máy Mac nhân viên (không cần Admin)

### Cách 1 (Khuyên dùng trên macOS 15 Sequoia+ — không bị Gatekeeper chặn)
Mở **Terminal** và dán 1 dòng lệnh (nhập tài khoản `akw` và mật khẩu tải khi được hỏi):
```bash
curl -fsSL -u akw https://updatemac.doclang.io.vn/install.sh | bash
```
Ứng dụng tự cài vào `~/Applications/AI Screen Helper.app` (hoặc `/Applications` nếu user có quyền ghi), tự tạo LaunchAgent khởi động cùng macOS và mở ngay nút nổi.

### Cách 2: Cài từ file `AIScreenHelper-Setup.dmg`
Mở file `.dmg`, chạy `Cài đặt AI Screen Helper.command` (hoặc kéo `AI Screen Helper.app` vào `Applications`). Lần đầu chạy, cấp 2 quyền **Screen Recording** và **Accessibility** theo hộp thoại hướng dẫn của ứng dụng.
"# AIHelperScreen-MAC" 
