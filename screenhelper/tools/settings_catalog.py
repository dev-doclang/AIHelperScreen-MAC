"""Danh mục trang macOS System Settings & Tiện ích hệ thống được phép mở + bộ nhận diện yêu cầu mở rõ ràng.

Nguyên tắc:
- Chỉ MỞ GIAO DIỆN qua ``/usr/bin/open`` (không thay đổi cấu hình máy, không sudo).
- Chỉ TỰ ĐỘNG mở khi người dùng có động từ mệnh lệnh yêu cầu mở rõ ràng (không mở khi người dùng chỉ kể lại lỗi).
- Tương thích macOS 14 Sonoma / macOS 15 Sequoia / macOS 26+.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
import subprocess
import sys

from ..brain.intent import fold_vi


@dataclass(frozen=True)
class SettingsTarget:
    key: str
    label: str
    launch: tuple[str, ...]        # ("uri", "x-apple.systempreferences:...") | ("app", "/System/Applications/...")
    keywords: tuple[str, ...] = ()
    weight: float = 1.0
    note: str = ""
    aliases: tuple[str, ...] = field(default_factory=tuple)


_T = SettingsTarget

CATALOG: tuple[SettingsTarget, ...] = (
    # ----- Mạng / Wi-Fi / IPv4 / DNS / VPN / Proxy -----
    _T(
        "x-apple.systempreferences:com.apple.wifi-settings-extension",
        "System Settings > Wi-Fi",
        ("uri", "x-apple.systempreferences:com.apple.wifi-settings-extension"),
        ("wifi", "wi-fi", "wi fi", "mang khong day", "wireless", "ssid"),
        weight=1.2,
        aliases=("wifi", "ms-settings:network-wifi"),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Network-Settings.extension",
        "System Settings > Network (Ethernet, IPv4, DNS, Proxy, Tường lửa)",
        ("uri", "x-apple.systempreferences:com.apple.Network-Settings.extension"),
        (
            "ipv4", "ip v4", "ipv6", "tcp/ip", "tcp ip", "cai dat ipv4", "cau hinh ipv4", "doi ipv4", "ip tinh",
            "static ip", "dhcp", "dia chi ip", "doi dns", "cai dat dns", "cau hinh dns", "dns", "card mang",
            "ethernet", "mang day", "cap mang", "mang lan", "proxy", "network settings", "cai dat mang",
            "ket noi mang", "hub mang", "usb lan",
        ),
        weight=1.3,
        note="Để xem/sửa IPv4 hoặc DNS: bấm vào mạng đang kết nối -> bấm Details... -> chọn tab TCP/IP hoặc DNS (sửa đổi có thể cần quyền Admin).",
        aliases=("network", "ncpa.cpl", "ms-settings:network-status", "ms-settings:network-ethernet", "ms-settings:network-proxy"),
    ),
    _T(
        "x-apple.systempreferences:com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension",
        "System Settings > VPN",
        ("uri", "x-apple.systempreferences:com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension"),
        ("vpn", "cai dat vpn", "cau hinh vpn"),
        weight=1.35,
        aliases=("ms-settings:network-vpn",),
    ),
    # ----- Máy in & Máy quét -----
    _T(
        "x-apple.systempreferences:com.apple.Print-Scan-Settings.extension",
        "System Settings > Printers & Scanners (Máy in & Máy quét)",
        ("uri", "x-apple.systempreferences:com.apple.Print-Scan-Settings.extension"),
        ("may in", "printer", "printers", "may scan", "scanner", "may quet", "airprint", "print queue", "hang doi in"),
        weight=1.3,
        aliases=("printers", "ms-settings:printers", "control printers"),
    ),
    # ----- Quyền riêng tư & Bảo mật (TCC / Gatekeeper) -----
    _T(
        "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
        "System Settings > Privacy & Security > Screen Recording (Ghi màn hình)",
        ("uri", "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"),
        ("screen recording", "ghi man hinh", "quyen chup man hinh", "quyen man hinh"),
        weight=1.55,
    ),
    _T(
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
        "System Settings > Privacy & Security > Accessibility (Trợ năng)",
        ("uri", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"),
        ("accessibility", "tro nang", "quyen tro nang"),
        weight=1.55,
    ),
    _T(
        "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
        "System Settings > Privacy & Security > Full Disk Access",
        ("uri", "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"),
        ("full disk access", "quyen truy cap toan bo o dia", "quyen o dia"),
        weight=1.5,
    ),
    _T(
        "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders",
        "System Settings > Privacy & Security > Files and Folders",
        ("uri", "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders"),
        ("files and folders", "quyen tep va thu muc", "quyen thu muc"),
        weight=1.5,
    ),
    _T(
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Camera",
        "System Settings > Privacy & Security > Camera",
        ("uri", "x-apple.systempreferences:com.apple.preference.security?Privacy_Camera"),
        ("camera", "webcam", "quyen camera"),
        weight=1.35,
        aliases=("ms-settings:privacy-webcam",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
        "System Settings > Privacy & Security > Microphone",
        ("uri", "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"),
        ("microphone", "micro", "quyen micro"),
        weight=1.45,
        aliases=("ms-settings:privacy-microphone",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.preference.security",
        "System Settings > Privacy & Security (Bảo mật & Gatekeeper)",
        ("uri", "x-apple.systempreferences:com.apple.preference.security"),
        ("privacy & security", "privacy and security", "bao mat", "gatekeeper", "open anyway", "filevault", "firewall", "tuong lua"),
        weight=1.15,
        aliases=("firewall.cpl", "windowsdefender:"),
    ),
    # ----- Hiển thị, Âm thanh, Bluetooth, Thiết bị nhập -----
    _T(
        "x-apple.systempreferences:com.apple.Displays-Settings.extension",
        "System Settings > Displays (Màn hình & Độ phân giải)",
        ("uri", "x-apple.systempreferences:com.apple.Displays-Settings.extension"),
        ("cai dat man hinh", "display", "displays", "do phan giai", "resolution", "do sang", "brightness", "man hinh roi", "man hinh phu", "night shift"),
        aliases=("ms-settings:display",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Sound-Settings.extension",
        "System Settings > Sound (Âm thanh, Loa & Micro)",
        ("uri", "x-apple.systempreferences:com.apple.Sound-Settings.extension"),
        ("am thanh", "sound", "loa", "speaker", "volume", "am luong", "tai nghe"),
        aliases=("ms-settings:sound", "mmsys.cpl"),
    ),
    _T(
        "x-apple.systempreferences:com.apple.BluetoothSettings",
        "System Settings > Bluetooth",
        ("uri", "x-apple.systempreferences:com.apple.BluetoothSettings"),
        ("bluetooth",),
        aliases=("ms-settings:bluetooth",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Keyboard-Settings.extension",
        "System Settings > Keyboard (Bàn phím, Bộ gõ & Phím tắt)",
        ("uri", "x-apple.systempreferences:com.apple.Keyboard-Settings.extension"),
        ("ban phim", "keyboard", "bo go", "input source", "go tieng viet", "phim tat"),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Trackpad-Settings.extension",
        "System Settings > Trackpad",
        ("uri", "x-apple.systempreferences:com.apple.Trackpad-Settings.extension"),
        ("trackpad", "ban di chuot", "touchpad"),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Mouse-Settings.extension",
        "System Settings > Mouse (Chuột)",
        ("uri", "x-apple.systempreferences:com.apple.Mouse-Settings.extension"),
        ("chuot", "mouse", "cuon chuot"),
        aliases=("ms-settings:mousetouchpad", "main.cpl"),
    ),
    # ----- Hệ thống (General: About, Storage, Update, Login Items, Date/Time, Region) -----
    _T(
        "x-apple.systempreferences:com.apple.SystemProfiler.AboutExtension",
        "System Settings > General > About (Thông tin máy Mac)",
        ("uri", "x-apple.systempreferences:com.apple.SystemProfiler.AboutExtension"),
        ("thong tin may", "about this mac", "about", "cau hinh may", "so seri", "serial number"),
        aliases=("ms-settings:about",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.settings.Storage",
        "System Settings > General > Storage (Dung lượng ổ đĩa)",
        ("uri", "x-apple.systempreferences:com.apple.settings.Storage"),
        ("dung luong", "o dia", "storage", "day o", "don rac", "macintosh hd"),
        aliases=("ms-settings:storagesense",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Software-Update-Settings.extension",
        "System Settings > General > Software Update (Cập nhật macOS)",
        ("uri", "x-apple.systempreferences:com.apple.Software-Update-Settings.extension"),
        ("software update", "cap nhat macos", "cap nhat phan mem", "update mac"),
        aliases=("ms-settings:windowsupdate",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.LoginItems-Settings.extension",
        "System Settings > General > Login Items & Extensions (Ứng dụng khởi động cùng Mac)",
        ("uri", "x-apple.systempreferences:com.apple.LoginItems-Settings.extension"),
        ("login items", "ung dung khoi dong", "khoi dong cung mac", "khoi dong cung may", "background items"),
        aliases=("ms-settings:startupapps",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Date-Time-Settings.extension",
        "System Settings > General > Date & Time (Ngày & Giờ)",
        ("uri", "x-apple.systempreferences:com.apple.Date-Time-Settings.extension"),
        ("ngay gio", "date time", "date & time", "date and time", "mui gio", "timezone", "dong ho"),
        aliases=("ms-settings:dateandtime",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Localization-Settings.extension",
        "System Settings > General > Language & Region (Ngôn ngữ, dấu chấm/phẩy số)",
        ("uri", "x-apple.systempreferences:com.apple.Localization-Settings.extension"),
        ("ngon ngu", "language", "region", "khu vuc", "dinh dang so", "dau phay", "dau cham", "dinh dang ngay thang"),
        weight=1.3,
        aliases=("intl.cpl", "ms-settings:regionlanguage"),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Sharing-Settings.extension",
        "System Settings > General > Sharing (Tên máy trên mạng & Chia sẻ)",
        ("uri", "x-apple.systempreferences:com.apple.Sharing-Settings.extension"),
        ("sharing", "chia se tep", "doi ten may", "ten may mac", "local hostname"),
        aliases=("sysdm.cpl",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Battery-Settings.extension",
        "System Settings > Battery (Pin & Chế độ nguồn)",
        ("uri", "x-apple.systempreferences:com.apple.Battery-Settings.extension"),
        ("pin", "battery", "tiet kiem pin", "low power mode", "nguon dien"),
        aliases=("ms-settings:powersleep", "powercfg.cpl"),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Lock-Screen-Settings.extension",
        "System Settings > Lock Screen (Màn hình khóa & Tự tắt màn hình)",
        ("uri", "x-apple.systempreferences:com.apple.Lock-Screen-Settings.extension"),
        ("lock screen", "man hinh khoa", "khoa man hinh", "tat man hinh", "screensaver"),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Notifications-Settings.extension",
        "System Settings > Notifications (Thông báo)",
        ("uri", "x-apple.systempreferences:com.apple.Notifications-Settings.extension"),
        ("thong bao", "notifications", "notification"),
        aliases=("ms-settings:notifications",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Desktop-Settings.extension",
        "System Settings > Desktop & Dock (Thanh Dock & Stage Manager)",
        ("uri", "x-apple.systempreferences:com.apple.Desktop-Settings.extension"),
        ("dock", "thanh dock", "stage manager", "desktop & dock"),
        aliases=("ms-settings:taskbar",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Wallpaper-Settings.extension",
        "System Settings > Wallpaper (Hình nền)",
        ("uri", "x-apple.systempreferences:com.apple.Wallpaper-Settings.extension"),
        ("hinh nen", "wallpaper", "background"),
        aliases=("ms-settings:personalization-background",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Touch-ID-Password-Settings.extension",
        "System Settings > Touch ID & Password",
        ("uri", "x-apple.systempreferences:com.apple.Touch-ID-Password-Settings.extension"),
        ("touch id", "van tay", "doi mat khau may", "login password"),
        aliases=("ms-settings:signinoptions",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Internet-Accounts-Settings.extension",
        "System Settings > Internet Accounts (Tài khoản Email/Lịch)",
        ("uri", "x-apple.systempreferences:com.apple.Internet-Accounts-Settings.extension"),
        ("internet accounts", "tai khoan email", "email va tai khoan"),
        aliases=("ms-settings:emailandaccounts",),
    ),
    _T(
        "x-apple.systempreferences:com.apple.Profiles-Settings.extension",
        "System Settings > General > Device Management (Cấu hình MDM công ty)",
        ("uri", "x-apple.systempreferences:com.apple.Profiles-Settings.extension"),
        ("profiles", "mdm", "device management", "cau hinh cong ty", "quan ly thiet bi"),
        aliases=("ms-settings:workplace",),
    ),
    # ----- Tiện ích chẩn đoán có sẵn của macOS -----
    _T(
        "app:activity-monitor",
        "Activity Monitor (Theo dõi tiến trình & RAM/CPU trên Mac)",
        ("app", "/System/Applications/Utilities/Activity Monitor.app"),
        ("activity monitor", "theo doi tac vu", "task manager", "quan ly tac vu"),
        weight=1.35,
    ),
    _T(
        "app:keychain-access",
        "Keychain Access / Passwords (Quản lý mật khẩu & chứng chỉ đã lưu)",
        ("app", "/System/Library/CoreServices/Applications/Keychain Access.app"),
        ("keychain", "keychain access", "chuoi khoa", "mat khau da luu", "chung chi", "credential manager"),
        weight=1.35,
        aliases=("control /name microsoft.credentialmanager",),
    ),
    # ----- Trang tổng System Settings (trọng số cực thấp để mọi trang cụ thể luôn thắng) -----
    _T(
        "x-apple.systempreferences:",
        "System Settings (Cài đặt hệ thống macOS)",
        ("uri", "x-apple.systempreferences:"),
        ("system settings", "system preferences", "cai dat he thong", "settings", "setting", "cai dat", "tuy chon he thong"),
        weight=0.04,
        aliases=("ms-settings:", "control"),
    ),
)

_BY_KEY: dict[str, SettingsTarget] = {t.key.lower(): t for t in CATALOG}
_ALIAS: dict[str, str] = {}
for _t in CATALOG:
    for _a in _t.aliases:
        _ALIAS[_a.lower()] = _t.key.lower()

ALLOWED_SETTINGS_TARGETS: dict[str, str] = {t.key: t.label for t in CATALOG}

_KW_RES: list[tuple[SettingsTarget, list[tuple[re.Pattern[str], int]]]] = [
    (t, [(re.compile(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])"), len(kw)) for kw in t.keywords])
    for t in CATALOG
]

_OPEN_VERB_RE = re.compile(
    r"(?<![\w])("
    r"mở|mo|bật|bat|"
    r"(?:vào|vao)(?=\s+(?:trang|cài đặt|cai dat|cấu hình|cau hinh|thiết lập|thiet lap|mục|muc|phần|phan|chỗ|cho|system|settings|setting|network|keychain|activity)\b)|"
    r"đưa (?:tôi |em |anh |mình )?(?:tới|đến|vào)|dua (?:toi |em |anh |minh )?(?:toi|den|vao)|"
    r"chuyển (?:tới|đến|sang)|chuyen (?:toi|den|sang)|đi (?:tới|đến)|di (?:toi|den)|truy cập|truy cap|"
    r"open|launch|go to|navigate to|take me to|show me"
    r")(?![\w])",
    re.IGNORECASE,
)

_NEGATION_OR_REPORT_RE = re.compile(
    r"\b(khong|chua|ko|k|chang)\s+(the\s+)?(mo|vao|bat|truy cap)\s+(duoc|len|ra)\b"
    r"|\b(mo|vao|bat|truy cap)\s+(\S+\s+){0,6}?(khong|ko|chang|chua)\s+(duoc|len|ra)\b"
    r"|\b(dung|khoi|khong can|ko can|dung co|chua can)\s+(tu\s+)?(mo|bat|vao)\b"
    r"|\b(tai sao|vi sao)\b.*\b(mo|vao|bat)\b"
    r"|\b(khi|luc|moi khi|moi lan|sau khi|vua|he)\s+(toi |em |anh |minh )?(mo|bat|vao)\b"
    r"|\b(mo|bat)\s+(\S+\s+){0,5}?(thi\s+)?(bi\s+loi|bao\s+loi|bi\s+do|bi\s+vang|bi\s+treo|khong\s+in\s+duoc)\b"
    r"|\b(can'?t|cannot|won'?t|unable to|failed to|don'?t|do not|when i|after i)\s+open\b"
)

_SETTINGS_NOUN_RE = re.compile(
    r"\b(cai dat|cau hinh|thiet lap|tuy chon|system settings|system preferences|settings|setting|privacy|security|keychain)\b"
)


@dataclass
class OpenIntent:
    has_verb: bool = False
    target: SettingsTarget | None = None
    score: float = 0.0
    allow_ai_fallback: bool = False


def normalize_settings_target(raw: str | None) -> SettingsTarget | None:
    if not raw:
        return None
    s = re.sub(r"\s+", " ", str(raw).strip().lower())
    key = s if s in _BY_KEY else _ALIAS.get(s, "")
    if not key:
        return None
    return _BY_KEY[key]


def resolve_settings_target(text: str) -> tuple[SettingsTarget | None, float, int]:
    folded = fold_vi(text or "")
    if not folded:
        return None, 0.0, -1
    best: SettingsTarget | None = None
    best_score = 0.0
    best_pos = -1
    for t, pats in _KW_RES:
        score = 0.0
        first = -1
        for rx, ln in pats:
            m = rx.search(folded)
            if m:
                score += ln
                if first < 0 or m.start() < first:
                    first = m.start()
        score *= t.weight
        if score > best_score:
            best, best_score, best_pos = t, score, first
    if best is None:
        return None, 0.0, -1
    return best, best_score, best_pos


def detect_open_intent(text: str) -> OpenIntent:
    raw = (text or "").strip()
    if not raw:
        return OpenIntent()
    low = raw.lower()
    folded = fold_vi(raw)
    if _NEGATION_OR_REPORT_RE.search(folded):
        return OpenIntent()
    verb = _OPEN_VERB_RE.search(low)
    if not verb:
        return OpenIntent()

    tail_raw = raw[verb.start() :]
    target, score, _pos = resolve_settings_target(tail_raw)
    if target is not None:
        return OpenIntent(has_verb=True, target=target, score=score, allow_ai_fallback=False)

    tail_folded = fold_vi(tail_raw)
    has_settings_noun = bool(_SETTINGS_NOUN_RE.search(tail_folded))
    return OpenIntent(has_verb=True, target=None, score=0.0, allow_ai_fallback=has_settings_noun)


def launch_settings_target(t: SettingsTarget) -> str:
    kind = t.launch[0]
    if sys.platform == "darwin":
        if kind == "uri":
            subprocess.Popen(["/usr/bin/open", t.launch[1]])
        elif kind == "app":
            subprocess.Popen(["/usr/bin/open", "-a", t.launch[1]])
        else:
            raise ValueError(f"Kiểu mở không hỗ trợ: {kind}")
    elif kind not in ("uri", "app"):
        raise ValueError(f"Kiểu mở không hỗ trợ: {kind}")
    return f"Đã mở {t.label} ({t.key})"


def open_settings_target(raw: str) -> str:
    t = normalize_settings_target(raw)
    if t is None:
        raise ValueError(f"Đích mở cài đặt không nằm trong danh sách cho phép: {raw!r}")
    return launch_settings_target(t)


def catalog_prompt_lines() -> str:
    return ", ".join(f"`{t.key}` ({t.label})" for t in CATALOG)
