# Playbook: Sự cố Mạng & Internet trên macOS (Không cần quyền Admin)

## 1. Phân loại nhanh bằng kết quả `network_check`
- **Chưa có IPv4 hoặc IP dạng `169.254.x.x` (Self-Assigned IP):** Máy đang tắt Wi-Fi, tuột cáp/hub USB-C Ethernet, hoặc router chưa cấp được DHCP.
- **Có IP + ping được Gateway, nhưng không ra được Internet:** Đường truyền mạng văn phòng ra ngoài đang gián đoạn, hoặc kẹt cấu hình Proxy trong `scutil --proxy`.
- **Kết nối được `1.1.1.1:443` nhưng không phân giải được tên miền:** Lỗi DNS của mạng hiện tại.

## 2. Các bước người dùng tự làm được trên macOS 14/15 (không cần Admin)
1. Bấm biểu tượng **Wi-Fi** trên thanh Menu Bar góc trên bên phải:
   - Đảm bảo **Wi-Fi** đang **Bật** và đã kết nối đúng SSID văn phòng (tránh tự bắt sang Wi-Fi khách).
   - Tắt Wi-Fi chờ 5 giây rồi bật lại để xin lại IP mới.
2. Nếu dùng cáp mạng qua Hub/Dock USB-C: rút Hub ra cắm sang cổng Thunderbolt/USB-C khác trên MacBook và kiểm tra trong `x-apple.systempreferences:com.apple.Network-Settings.extension` (**System Settings > Network**).
3. Nếu mạng Wi-Fi có trang xác nhận (Captive Portal): mở Safari và truy cập `http://captive.apple.com` hoặc `http://neverssl.com`.

## 3. Khi nào cần Chuyển IT
- Đổi cấu hình DNS/IPv4 tĩnh hoặc tắt mở Network Filter / Proxy khi máy bị khóa quyền bởi MDM / đòi mật khẩu Admin.
- Lỗi chứng chỉ `802.1X` của Wi-Fi doanh nghiệp hoặc toàn bộ văn phòng cùng mất kết nối Gateway.
