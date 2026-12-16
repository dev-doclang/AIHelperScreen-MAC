# Playbook: Kiểm tra & Kết nối VPN Công ty trên macOS (Không cần quyền Admin)

## 1. Kiểm tra điều kiện tiên quyết (dựa trên `vpn_status` và `network_check`)
1. **Kiểm tra Internet trước:** Nếu `internet_ok = false`, VPN không thể kết nối. Hãy kiểm tra Wi-Fi / mạng LAN trước.
2. **Xem phần mềm hoặc cấu hình VPN trên máy:** Dựa vào `installed_clients`, `running_clients` và `macos_vpn_services` (`scutil --nc list`):
   - Nếu máy chưa cài ứng dụng VPN và chưa có cấu hình VPN trong System Settings: việc cài mới VPN / System Extension thường đòi quyền Admin -> hướng dẫn bấm **Chuyển IT**.

## 2. Hướng dẫn kết nối theo loại VPN trên máy Mac
- **FortiClient / Cisco Secure Client / GlobalProtect / WireGuard / Tailscale / NetBird:** Bấm vào biểu tượng ứng dụng VPN trên thanh **Menu Bar** góc trên bên phải (hoặc mở từ Launchpad / Applications) -> chọn cấu hình công ty -> bấm **Connect** và nhập mật khẩu / mã OTP nếu được hỏi.
- **VPN tích hợp sẵn của macOS:** Mở `x-apple.systempreferences:com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension` (**System Settings > VPN**) -> gạt công tắc sang **Bật** cạnh tên VPN công ty.

## 3. Lỗi thường gặp tự xử lý được
- **Sai mật khẩu / OTP hết hạn:** Kiểm tra đồng hồ MacBook đã bật tự động đồng bộ giờ chưa, nhập lại mật khẩu mới nhất.
- **Mạng Wi-Fi công cộng chặn cổng UDP/VPN:** Thử kết nối qua Personal Hotspot 4G/5G từ điện thoại để đối chiếu.
- **Lỗi System Extension Blocked / Certificate Expired / Missing Profile:** Cần quyền Admin hoặc cấu hình MDM -> hướng dẫn bấm **Chuyển IT**.
