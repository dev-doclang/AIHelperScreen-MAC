# Kho tri thức riêng của công ty (`knowledge/`)

Thư mục này mặc định để trống lúc mới triển khai.
Sau khi triển khai, bạn có thể đặt các file `.md` hoặc `.txt` (UTF-8) vào thư mục `knowledge/` trên nguồn cấu hình tập trung (HTTP server `http://192.168.10.65:7020/central/` hoặc SMB Share), rồi chạy `python3 scripts/make_manifest.py <thư-mục-central>` để cập nhật `manifest.json`.

Ví dụ các file nên thêm cho macOS:
- `vpn_congty.md`: địa chỉ VPN gateway, cấu hình FortiClient / WireGuard / NetBird trên macOS.
- `may_in_theo_tang.md`: danh sách IP máy in AirPrint / LPD / IPP theo tầng cho macOS.
- `smb_fileserver.md`: đường dẫn `smb://filesrv/...` trên Finder (`⌘K`) và phân quyền.
- `quy_trinh_it.md`: số nội bộ IT, email `helpdesk@anhkhuewatch.com.vn`.

App tự đồng bộ về máy Mac người dùng và tìm kiếm bằng BM25 (hỗ trợ cả tiếng Việt có dấu và không dấu).
