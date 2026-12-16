# Playbook: Máy in & Lỗi in ấn trên macOS (Không cần quyền Admin)

## 1. Kiểm tra nhanh bằng `printer_status` (CUPS `lpstat`)
- Kiểm tra xem máy đã có máy in nào trong danh sách `printers` chưa và `default_printer` là máy nào.
- Nếu máy in ở trạng thái `disabled` / `paused` (Tạm dừng) hoặc có lệnh in bị kẹt trong `jobs`, kiểm tra hàng đợi trong **Print Center**.

## 2. Xem hàng đợi in & xóa lệnh in bị kẹt của chính mình
1. Mở `x-apple.systempreferences:com.apple.Print-Scan-Settings.extension` (**System Settings > Printers & Scanners**).
2. Bấm vào tên máy in đang dùng -> bấm nút **Printer Queue...** (mở ứng dụng **Print Center**).
3. Nếu máy in đang hiện trạng thái *Paused* (Tạm dừng): bấm nút **Resume** (Tiếp tục) ở thanh trên của cửa sổ Print Center.
4. Nếu lệnh in của chính bạn đang báo lỗi kẹt: bấm nút dấu **`×`** bên cạnh lệnh in đó để hủy rồi thử in lại (`⌘ + P`).

## 3. Đặt máy in mặc định
- Vào **System Settings > Printers & Scanners** -> tại dòng **Default printer**, chọn đúng tên máy in văn phòng thường dùng thay vì *Last Printer Used*.

## 4. Khi nào cần Chuyển IT
- Máy Mac bị khóa quyền thêm máy in mới (đòi tài khoản Admin hoặc thuộc nhóm `_lpadmin`), hoặc cần cài driver `.pkg` riêng của hãng (Canon/Ricoh/HP/Konica).
- Máy in báo hết mực, kẹt giấy vật lý hoặc không phản hồi kết nối mạng từ máy chủ in.
