"""Điểm vào chính của ứng dụng AI Screen Helper trên macOS (Apple Silicon, macOS 14+).

Tham số tùy chọn cho IT:
  --admin-config   Mở hộp thoại cấu hình kết nối AI (yêu cầu mật khẩu quản trị).
  --self-test      Kiểm tra toàn bộ thư viện native (_ssl, httpx, Pillow, PySide6, PyObjC) sau khi đóng gói .app.
"""
from __future__ import annotations

import os
import sys


def _acquire_single_instance_lock():
    """Giữ khóa đơn tiến trình trên POSIX (fcntl.flock) trong ~/Library/Application Support/AIScreenHelper/instance.lock."""
    if sys.platform != "darwin":
        return object()
    try:
        import fcntl

        from screenhelper.config import user_data_dir

        lock_path = user_data_dir() / "instance.lock"
        fp = open(lock_path, "w", encoding="utf-8")
        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fp.write(str(os.getpid()))
        fp.flush()
        return fp
    except OSError:
        return None


def _run_runtime_selftest() -> int:
    """Kiểm tra toàn bộ thư viện native trong bản đóng gói .app trên macOS Apple Silicon."""
    import ssl

    import httpx
    import PIL.Image  # noqa: F401
    import PySide6.QtWidgets  # noqa: F401
    import yaml  # noqa: F401

    if sys.platform == "darwin":
        import AppKit  # type: ignore[import-not-found]  # noqa: F401
        import ApplicationServices  # type: ignore[import-not-found]  # noqa: F401
        import Quartz  # type: ignore[import-not-found]  # noqa: F401
        import ScreenCaptureKit  # type: ignore[import-not-found]  # noqa: F401

    ctx = ssl.create_default_context()
    assert ctx is not None
    with httpx.Client(verify=True) as _cli:
        pass
    return 0


def main() -> int:
    if "--self-test" in sys.argv:
        return _run_runtime_selftest()

    admin_cfg = "--admin-config" in sys.argv
    lock_handle = _acquire_single_instance_lock()
    if lock_handle is None and not admin_cfg:
        return 0

    from PySide6.QtWidgets import QApplication

    from screenhelper.app import ScreenHelperController
    from screenhelper.capture.macutil import configure_accessory_app
    from screenhelper.config import APP_DISPLAY_NAME
    from screenhelper.logging_setup import setup_logging
    from screenhelper.updater import check_and_stage_update_background

    setup_logging()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_DISPLAY_NAME)
    app.setQuitOnLastWindowClosed(False)
    configure_accessory_app()

    check_and_stage_update_background()

    controller = ScreenHelperController(app, force_admin_config=admin_cfg)
    controller.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
