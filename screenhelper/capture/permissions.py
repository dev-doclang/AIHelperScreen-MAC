"""Kiểm tra và điều hướng cấp quyền TCC trên macOS (Screen Recording & Accessibility).

Không dùng lệnh sudo hay can thiệp TCC.db — chỉ gọi API chính thức của Apple và mở đúng trang System Settings.
"""
from __future__ import annotations

from dataclasses import dataclass
import logging
import subprocess
import sys

log = logging.getLogger(__name__)

SCREEN_RECORDING_URI = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
ACCESSIBILITY_URI = "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"


@dataclass(frozen=True)
class PermissionStatus:
    screen_recording: bool
    accessibility: bool

    @property
    def all_granted(self) -> bool:
        return self.screen_recording and self.accessibility


def is_accessibility_trusted(prompt: bool = False) -> bool:
    if sys.platform != "darwin":
        return True
    try:
        import ApplicationServices as AS  # type: ignore[import-not-found]

        if prompt:
            opts = {AS.kAXTrustedCheckOptionPrompt: True}
            return bool(AS.AXIsProcessTrustedWithOptions(opts))
        return bool(AS.AXIsProcessTrusted())
    except Exception as e:
        log.debug("Không kiểm tra được AXIsProcessTrusted: %s", e)
        return False


def is_screen_recording_granted(prompt: bool = False) -> bool:
    if sys.platform != "darwin":
        return True
    try:
        import Quartz  # type: ignore[import-not-found]

        ok = bool(Quartz.CGPreflightScreenCaptureAccess())
        if not ok and prompt:
            ok = bool(Quartz.CGRequestScreenCaptureAccess())
        return ok
    except Exception as e:
        log.debug("Không kiểm tra được CGPreflightScreenCaptureAccess: %s", e)
        return False


def check_permissions(prompt_accessibility: bool = False, prompt_screen: bool = False) -> PermissionStatus:
    return PermissionStatus(
        screen_recording=is_screen_recording_granted(prompt=prompt_screen),
        accessibility=is_accessibility_trusted(prompt=prompt_accessibility),
    )


def open_screen_recording_settings() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        subprocess.Popen(["/usr/bin/open", SCREEN_RECORDING_URI])
        return True
    except Exception as e:
        log.warning("Không mở được trang Screen Recording: %s", e)
        return False


def open_accessibility_settings() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        subprocess.Popen(["/usr/bin/open", ACCESSIBILITY_URI])
        return True
    except Exception as e:
        log.warning("Không mở được trang Accessibility: %s", e)
        return False
