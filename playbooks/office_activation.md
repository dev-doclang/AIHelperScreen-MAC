# Playbook: Kích hoạt Word / Excel / Office for Mac (Hợp lệ, không cần quyền Admin)

## Nguyên tắc
Chỉ hướng dẫn kích hoạt bản quyền hợp lệ của công ty (đăng nhập tài khoản Microsoft 365 công ty, hoặc Volume License Serializer do IT cài đặt). Tuyệt đối không nhắc tới công cụ crack hay lệnh `sudo`.

## 1. Nhận diện theo kết quả `office_license_status`

### Trường hợp A: Bản Microsoft 365 đăng nhập tài khoản
Người dùng tự xử lý được không cần Admin:
1. Mở **Microsoft Word** (hoặc Excel) trên Mac -> bấm vào tên ứng dụng **Word** trên thanh Menu Bar góc trên bên trái (cạnh biểu tượng ) -> chọn **Activate Microsoft 365** hoặc **Sign In...** (hoặc bấm nút **Activate / Sign In** trên thanh thông báo màu vàng đầu tài liệu).
2. Đăng nhập bằng **email công ty** được cấp bản quyền Microsoft 365.
3. Sau khi đăng nhập thành công, nhấn **`⌘ + Q`** thoát hẳn Word/Excel rồi mở lại để nhận quyền chỉnh sửa.

### Trường hợp B: Công ty dùng gói Volume License Serializer (`com.microsoft.office.licensingV2.plist`)
- Gói cấp phép Volume License `.pkg` trên macOS yêu cầu quyền Admin (hoặc đẩy từ MDM) để cài vào `/Library/Preferences/`.
- Nếu máy báo *Activate Office to create and edit* (chế độ *View Only*) mà công ty không dùng tài khoản M365 cá nhân -> hướng dẫn người dùng bấm **Chuyển IT** để IT đẩy lại gói Volume License Serializer.
