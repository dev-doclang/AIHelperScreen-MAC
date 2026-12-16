# PROGRESS — AI Screen Helper for macOS (Apple Silicon)

- **Cập nhật:** 2026-12-16 14:05 (ICT)
- **Nhánh Git:** `main`
- **Trạng thái:** Hoàn thành mã nguồn, bộ đóng gói & bộ kiểm thử `v0.1.0` (**53/53 bài test `pytest` PASSED**) dành cho **macOS 14+ (Apple Silicon `arm64`)** tại `D:\AIHelperScreen-MAC` — sẵn sàng chuyển sang máy Mac Apple Silicon để chạy `scripts/build_mac.sh` tạo `.app` / `.dmg` / `.zip`

## Mục tiêu hiện tại
Triển khai **AI Screen Helper cho macOS** (`arm64`, macOS 14 Sonoma / macOS 15 Sequoia / macOS 26+) tương đương toàn bộ 6 nhóm tính năng của bản Windows `v0.3.3`, hoạt động 100% bằng quyền user thường (không `sudo`), tối ưu cho `Qwen3.5-9B` (vLLM non-think), ký chứng chỉ nội bộ `"AIScreenHelper Internal"` và tự cập nhật từ `http://192.168.10.65:7020/updates/mac/`.

## Đã hoàn thành
- **Giai đoạn 1 — Cấu trúc dự án & Cấu hình lõi macOS (`screenhelper/config.py`, `logging_setup.py`, `central.py`, `llm/client.py`, `brain/intent.py`, `knowledge.py`, `suggestions.py`, `playbooks/*.md`):**
  - Chuẩn hóa đường dẫn macOS: `~/Library/Application Support/AIScreenHelper/config.yaml`, `~/Library/Logs/AIScreenHelper/app.log` và đọc cấu hình nhúng trong `AI Screen Helper.app/Contents/Resources/` theo mô hình **Client-First**.
  - Kế thừa kiến trúc tách 2 model (`llm.model` & `llm.fast_model`), `max_tool_rounds=4`, `on_reset_stream` xóa chữ đoán sớm ở vòng trung gian có `tool_calls`.
  - Việt hóa toàn bộ 5 playbook (`common_errors.md`, `network.md`, `office_activation.md`, `printer.md`, `vpn.md`) theo đúng chuẩn macOS (Finder `⌘K` `smb://`, Force Quit `⌘⌥Esc`, System Settings, Print Center CUPS, Gatekeeper, Office for Mac).
- **Giai đoạn 2 — Lớp nền macOS Native (`screenhelper/capture/permissions.py`, `macutil.py`, `screen.py`, `ax.py`, `snapshot.py`, `watcher.py`, `clipboard.py`, `ui/hotkey.py`):**
  - Chụp màn hình **100% trong RAM** bằng `ScreenCaptureKit` (`SCScreenshotManager`), tự loại trừ tiến trình & cửa sổ của chính app (`SCContentFilter` + `NSWindowSharingNone`), tuyệt đối không gọi `screencapture` ghi file ra đĩa.
  - Cấu hình `NSWindow` (`NSFloatingWindowLevel` / `NSStatusWindowLevel`, `canJoinAllSpaces`, `fullScreenAuxiliary`) và `NSApplicationActivationPolicyAccessory` (`LSUIElement`) để nổi mượt trên mọi Space/Full-screen mà không chiếm chỗ trên Dock.
  - Đọc cây Accessibility `AXUIElement` có giới hạn thời gian (`ax.py`), ưu tiên phát hiện `AXSheet`, `AXDialog`, `AXSystemDialog` đính kèm cửa sổ và chấm điểm hộp thoại lỗi.
  - Theo dõi đổi ứng dụng thời gian thực qua `NSWorkspaceDidActivateApplicationNotification` + vòng kiểm tra `600ms`.
  - Phím tắt toàn cục mặc định **`⌘⇧Space`** (`cmd+shift+space`) qua Carbon `RegisterEventHotKey` (tự nuốt phím, không cần đợi Accessibility) kèm fallback `NSEvent`.
  - Bộ kiểm tra quyền TCC (`AXIsProcessTrustedWithOptions`, `CGPreflightScreenCaptureAccess`) và điều hướng mở thẳng trang `Privacy & Security`.
- **Giai đoạn 3 — Discovery, 8 Tool Chẩn đoán Chỉ đọc, System Settings & Prompt macOS (`env/discovery.py`, `tools/runner.py`, `tools/system_diagnostics.py`, `tools/settings_catalog.py`, `tools/registry.py`, `brain/prompts.py`):**
  - Tự động dò phiên bản macOS (`sw_vers`, hỗ trợ Sonoma 14 / Sequoia 15 / Tahoe 26), chip Apple Silicon (`sysctl`), RAM, tên máy, mạng (`ifconfig` lọc bỏ `utun` IPv6 hệ thống của iCloud/AirDrop, `scutil --dns`, `route`), VPN (`scutil --nc list` + 8 hãng VPN), máy in CUPS (`lpstat -p -d -v -o`), Office for Mac (`licensingV2.plist` / M365).
  - Khử thiên kiến VPN: nhận diện `EnvProfile.on_corporate_lan` và gỡ dòng cảnh báo VPN tắt khỏi `to_prompt_summary()` mặc định.
  - Bộ tool sâu chỉ đọc (100% mảng `argv`, cấm `sudo`): `system_health_check` (`vm_stat`, dung lượng `/` & `/Volumes/*`, `scutil --proxy`, `/etc/hosts`, `ps`, `mount -t smbfs`, `lsof`, cờ `com.apple.quarantine` và đọc chủ sở hữu khóa `~$` Word/Excel), `app_event_logs` (báo cáo crash/hang `.ips` JSON trong `DiagnosticReports` + `log show`), `service_status` (`launchctl list` + CUPS), `network_check` (`smb://`, `afp://`, `\\server\share`, đa cổng TCP song song + `_interpret_host_probe`).
  - Danh mục **34 trang `System Settings` (`x-apple.systempreferences:`) & Tiện ích macOS** (`Activity Monitor`, `Keychain Access`), khóa chặt `open_settings_page` chỉ mở khi người dùng có động từ yêu cầu mở rõ ràng.
- **Giai đoạn 4 — Giao diện Obsidian HUD, Chuyển IT, Quyền TCC & Giới thiệu (`ui/icons.py`, `motion.py`, `bubble.py`, `panel.py`, `tray.py`, `highlight_overlay.py`, `permissions_dialog.py`, `about_dialog.py`, `settings_dialog.py`, `brain/ticket.py`):**
  - Đồng bộ 100% thiết kế Obsidian HUD 60 FPS, font Apple hệ thống (`.AppleSystemUIFont` / `SF Pro Text` / `SF Mono`), biểu tượng Menu Bar dạng template mask (`setIsMask(True)`), kiểm tra `accessibilityDisplayShouldReduceMotion`.
  - Sửa chuẩn hệ tọa độ Retina trên macOS cho `HighlightOverlay` (không chia đôi DPR lần thứ hai trên `CGWindowBounds`).
  - Hộp thoại `PermissionsDialog` theo dõi trực tiếp trạng thái cấp quyền `Screen Recording` & `Accessibility` mỗi `1.2s` + dải banner nhắc cấp quyền trên HUD.
  - Tự khởi động cùng macOS qua per-user LaunchAgent `~/Library/LaunchAgents/vn.anhkhuewatch.aiscreenhelper.plist` (không cần Admin).
  - `Chuyển IT` mở bản nháp **Microsoft Outlook for Mac** qua `osascript` truyền biến môi trường an toàn (chống AppleScript injection), tự fallback sang `mailto:` (**Mail.app** / trình mail mặc định) + sao chép Clipboard.
  - Giữ nguyên khóa mật khẩu SHA-256 có salt cho `SettingsDialog` và thông tin tác giả **Độc Lang — Phòng CNTT** trong `AboutDialog`.
- **Giai đoạn 5 & 6 — Auto-Updater, Đóng gói `.app`/`.dmg`/`.zip` & Kiểm thử (`updater.py`, `app.py`, `main.py`, `build_mac.spec`, `scripts/*.sh`, `assets/AppIcon.icns`, `tests/*`):**
  - `updater.py` tải gói `.zip` từ `/updates/mac/`, kiểm tra SHA-256, chặn zip-slip và gói `.exe` nhầm từ Windows, giải nén bằng `/usr/bin/ditto -x -k` bảo toàn symlink Frameworks + chữ ký `codesign`, gỡ `com.apple.quarantine` và hoán đổi `.app` nguyên tử không cần `sudo`.
  - Hoàn thiện `scripts/create_signing_cert.sh`, `scripts/build_mac.sh`, `scripts/embed_mac_config.py`, `scripts/install_remote.sh`, `assets/AppIcon.icns` (`147.5 KB`) và `.gitattributes` khóa dòng `LF` cho toàn bộ script shell.
  - **53/53 bài test `pytest` PASSED (`0.87s`)** + `main.py --self-test` đạt `ExitCode=0`.

## Còn lại / Backlog tiếp theo (Thực hiện trên máy Mac Apple Silicon)
1. Đẩy hoặc chép thư mục `D:\AIHelperScreen-MAC` sang máy Mac Apple Silicon.
2. Trên máy Mac build (chạy 1 lần duy nhất): `bash scripts/create_signing_cert.sh` để tạo chứng chỉ nội bộ `"AIScreenHelper Internal"` và cất file backup `.p12`.
3. Chạy đóng gói bản chính thức:
   ```bash
   bash scripts/build_mac.sh \
     --version 0.1.0 \
     --config /duong-dan/config-that.yaml \
     --lock-local-settings \
     --update-url http://192.168.10.65:7020/updates/mac/
   ```
4. Tạo thư mục con `/home/thanh/Documents/Project/aiscreenhelper-update/public/updates/mac/` trên máy chủ `192.168.10.65` (hoặc qua share `\\192.168.10.65\aiscreenhelper-updates\mac`) và chép `release/AIScreenHelper-macOS-arm64.zip`, `release/version.json`, `release/install.sh` lên đó.
5. Test cài đặt 1 dòng lệnh `curl -fsSL http://192.168.10.65:7020/updates/mac/install.sh | bash` trên MacBook, cấp quyền `Screen Recording` + `Accessibility`, bấm `⌘⇧Space` kiểm tra chụp màn hình, gọi tool và `Chuyển IT`.

## Điểm cần lưu ý
- Ảnh chụp màn hình chỉ nằm trên RAM (`ScreenCaptureKit` -> `CGImage` -> `PIL.Image`), giải phóng ngay bằng `dispose()`.
- Không dùng `sudo` hay `with administrator privileges` ở bất kỳ đâu trong codebase.
- Giữ kỹ file backup chứng chỉ `AIScreenHelper-Internal-Signing-Backup.p12` sau khi tạo lần đầu trên Mac để các máy Mac build khác (nếu đổi máy) vẫn ký cùng một định danh, không làm mất quyền TCC của nhân viên.
- Luôn commit `.ai/PROGRESS.md` cùng mã nguồn.

## Quyết định gần đây
| Thời điểm | Quyết định | Lý do |
|---|---|---|
| 2026-12-16 | Giải nén gói auto-update `.zip` bằng `/usr/bin/ditto -x -k` (sau khi quét path-traversal) và chặn gói `.exe` trong `updater.py` | Bảo toàn 100% symlink của `Qt*.framework` / `Python.framework` và chữ ký `codesign` bên trong `.app`, đồng thời tránh lỗi nếu trỏ nhầm feed Windows |
| 2026-12-16 | Dùng Carbon `RegisterEventHotKey` làm kênh chính cho `⌘⇧Space` (fallback `NSEvent`) | Nuốt phím sạch không gây tiếng bíp trên app đang mở và hoạt động ngay cả trước khi người dùng kịp bật quyền Accessibility |
| 2026-12-16 | Truyền nội dung email vào `osascript` Outlook qua biến môi trường (`system attribute`) thay vì nối chuỗi AppleScript | Chống tuyệt đối lỗi vỡ cú pháp hoặc AppleScript injection khi log lỗi có dấu nháy kép, ký tự xuống dòng |
| 2026-12-16 | Chọn Python + PySide6 + PyObjC trên macOS 14+ (`arm64`), ký chứng chỉ nội bộ `"AIScreenHelper Internal"` và cài qua `~/Applications` / `curl` | Giữ trọn bộ não & giao diện Obsidian HUD của bản Windows, dùng `ScreenCaptureKit` chuẩn mới, bảo toàn quyền TCC khi auto-update mà không cần tài khoản Apple Developer trả phí |

## Quy ước làm việc của AI Agent (AI Conventions)
- Mọi module giao tiếp PyObjC / CLI macOS phải bọc kiểm tra `sys.platform == "darwin"` và tách hàm parser thuần Python để chạy `pytest` trên cả Windows lẫn macOS.
- Giữ `.gitattributes` (`eol=lf`) cho toàn bộ `*.sh`, `*.command`, `*.plist` để không bao giờ phát sinh lỗi `CRLF` khi sửa code trên Windows rồi pull sang Mac.
- Luôn đọc và cập nhật `.ai/PROGRESS.md` ở đầu và cuối mỗi phiên làm việc.
