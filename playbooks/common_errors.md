# Playbook: Các lỗi macOS & Văn phòng thường gặp (Không cần quyền Admin)

## 1. Ứng dụng bị treo (Con trỏ cầu vồng xoay / Application Not Responding)
- Chờ 15–20 giây nếu vừa mở file Excel/Word nặng trên ổ mạng SMB.
- Nếu ứng dụng vẫn treo cứng: nhấn tổ hợp **`⌘ + Option + Esc`** để mở cửa sổ **Force Quit Applications** -> chọn ứng dụng đang *(Not Responding)* -> bấm **Force Quit** (chỉ đóng ứng dụng của chính người dùng nên không cần Admin). Mở lại ứng dụng để khôi phục bản AutoRecovery.

## 2. Lỗi tệp đang bị khóa hoặc chỉ đọc ("file is locked for editing" / "in use")
- Dùng `system_health_check(check_path=...)` để kiểm tra tiến trình đang mở tệp và file khóa `~$` của Word/Excel nhằm biết ai đang mở tệp đó.
- Đóng cửa sổ ứng dụng đang giữ tệp hoặc nhờ đồng nghiệp đang mở trên thư mục SMB lưu và đóng lại.

## 3. Ổ đĩa Macintosh HD bị đầy (Your disk is almost full)
Tài khoản thường tự dọn được các mục trong thư mục cá nhân:
- Mở `x-apple.systempreferences:com.apple.settings.Storage` (**System Settings > General > Storage**) -> dọn **Trash** (Thùng rác), mục **Downloads** và các tệp đính kèm lớn không còn dùng.

## 4. Không mở được thư mục chia sẻ nội bộ (`smb://server/share` trên Finder `⌘K`)
- Dùng `network_check(host="server", port=445)` kiểm tra phân giải DNS và cổng SMB `445`, hoặc `system_health_check` kiểm tra lỗi truy cập đường dẫn `/Volumes/...`.
- Nếu cổng `445` thông suốt nhưng báo sai tài khoản hoặc *You do not have permission to access this server*: kiểm tra đăng nhập đúng tài khoản Domain công ty (dạng `DOMAIN\username` hoặc `username@domain`), nếu thiếu phân quyền thư mục thì bấm **Chuyển IT** kèm đường dẫn `smb://...`.

## 5. Cảnh báo Gatekeeper ("cannot be opened because Apple cannot check it for malicious software")
- Trên macOS 15 Sequoia+: mở `x-apple.systempreferences:com.apple.preference.security` (**System Settings > Privacy & Security**), kéo xuống cuối phần **Security** xem có nút **Open Anyway** không; nếu đòi tài khoản Admin để xác nhận thì bấm **Chuyển IT**.
