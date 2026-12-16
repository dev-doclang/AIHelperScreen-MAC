# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

ROOT = Path(SPECPATH)
ICNS = ROOT / "assets" / "AppIcon.icns"

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "playbooks"), "playbooks"),
        (str(ROOT / "knowledge"), "knowledge"),
        (str(ROOT / "config.yaml"), "."),
    ],
    hiddenimports=[
        "ssl",
        "_ssl",
        "objc",
        "Foundation",
        "AppKit",
        "Quartz",
        "ApplicationServices",
        "ScreenCaptureKit",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.QtMultimedia",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "pytest",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AIScreenHelper",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="arm64",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AIScreenHelper",
)

app = BUNDLE(
    coll,
    name="AI Screen Helper.app",
    icon=str(ICNS) if ICNS.is_file() else None,
    bundle_identifier="vn.anhkhuewatch.aiscreenhelper",
    info_plist={
        "CFBundleName": "AI Screen Helper",
        "CFBundleDisplayName": "AI Screen Helper",
        "CFBundleIdentifier": "vn.anhkhuewatch.aiscreenhelper",
        "CFBundleShortVersionString": "0.1.0",
        "CFBundleVersion": "0.1.0",
        "LSMinimumSystemVersion": "14.0",
        "LSUIElement": True,
        "NSHighResolutionCapable": True,
        "NSSupportsAutomaticGraphicsSwitching": True,
        "NSScreenCaptureUsageDescription": "AI Screen Helper chỉ chụp ảnh cửa sổ đang mở trên RAM khi bạn bấm Kiểm tra lỗi nhanh để hỗ trợ kỹ thuật (không bao giờ lưu ảnh ra ổ đĩa).",
        "NSAppleEventsUsageDescription": "AI Screen Helper cần quyền mở cửa sổ soạn thư trong Microsoft Outlook / Mail khi bạn bấm Chuyển IT.",
    },
)
