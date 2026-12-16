from __future__ import annotations

import json

import pytest

from screenhelper.tools import settings_catalog as sc
from screenhelper.tools.registry import OPEN_SETTINGS_TOOL, TOOL_SCHEMAS, execute_tool, tools_for_turn


@pytest.mark.parametrize(
    "text, expected",
    [
        ("mở cài đặt wifi", "x-apple.systempreferences:com.apple.wifi-settings-extension"),
        ("Mở giúp em cài đặt IPv4", "x-apple.systempreferences:com.apple.Network-Settings.extension"),
        ("vào chỗ đổi DNS cho card mạng", "x-apple.systempreferences:com.apple.Network-Settings.extension"),
        ("mở cài đặt máy in", "x-apple.systempreferences:com.apple.Print-Scan-Settings.extension"),
        ("mở cài đặt VPN", "x-apple.systempreferences:com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension"),
        ("mở quyền ghi màn hình", "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"),
        ("mở quyền trợ năng accessibility", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"),
        ("mở keychain để xóa mật khẩu đã lưu", "app:keychain-access"),
        ("mở activity monitor xem RAM", "app:activity-monitor"),
        ("mở chỉnh dấu phẩy dấu chấm số cho Excel", "x-apple.systempreferences:com.apple.Localization-Settings.extension"),
        ("mở dung lượng ổ đĩa Macintosh HD", "x-apple.systempreferences:com.apple.settings.Storage"),
        ("mở ứng dụng khởi động cùng Mac", "x-apple.systempreferences:com.apple.LoginItems-Settings.extension"),
        ("mở system settings", "x-apple.systempreferences:"),
    ],
)
def test_detect_explicit_open_requests_macos(text, expected):
    intent = sc.detect_open_intent(text)
    assert intent.has_verb is True
    assert intent.target is not None, text
    assert intent.target.key == expected


@pytest.mark.parametrize(
    "text",
    [
        "Word không mở được",
        "mở wifi không lên",
        "màn hình bị mờ quá",
        "kiểm tra VPN giúp tôi",
        "Tại sao không vào được mạng?",
        "tại sao mở cài đặt wifi lại bị đơ?",
        "khi mở VPN thì báo lỗi",
        "tôi bấm vào nút in nhưng máy in không chạy",
        "khi mở Excel thì báo lỗi bản quyền",
        "đừng mở cài đặt máy in",
        "cài đặt ipv4 mở ở đâu?",
        "I can't open printer settings",
        "",
    ],
)
def test_no_auto_open_without_explicit_request_macos(text):
    intent = sc.detect_open_intent(text)
    assert intent.target is None
    assert intent.allow_ai_fallback is False


def test_normalize_aliases_and_rejects_unknown():
    # Hỗ trợ cả alias quen thuộc từ Windows nếu nguồn kiến thức chung trả về
    assert sc.normalize_settings_target("ncpa.cpl").key == "x-apple.systempreferences:com.apple.Network-Settings.extension"
    assert sc.normalize_settings_target("ms-settings:printers").key == "x-apple.systempreferences:com.apple.Print-Scan-Settings.extension"
    for bad in ["/bin/sh", "sudo", "terminal", "http://evil.example", "rm -rf"]:
        assert sc.normalize_settings_target(bad) is None


def test_open_tool_gated_by_default():
    names_default = [t["function"]["name"] for t in TOOL_SCHEMAS]
    assert OPEN_SETTINGS_TOOL not in names_default
    assert OPEN_SETTINGS_TOOL not in [t["function"]["name"] for t in tools_for_turn(False)]
    assert OPEN_SETTINGS_TOOL in [t["function"]["name"] for t in tools_for_turn(True)]

    blocked = json.loads(
        execute_tool(OPEN_SETTINGS_TOOL, '{"target": "x-apple.systempreferences:com.apple.Network-Settings.extension"}')
    )
    assert "error" in blocked and "KHÔNG yêu cầu" in blocked["error"]
