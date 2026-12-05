# -*- mode: python ; coding: utf-8 -*-
"""Cross-platform PyInstaller spec for CET Sprint.

Build with::

    pyinstaller --noconfirm --clean packaging/cet_sprint.spec

Outputs:
  macOS   dist/CET Sprint.app
  Windows dist/CET Sprint/CET Sprint.exe
  Linux   dist/CET Sprint/CET Sprint
"""
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
RESOURCES = ROOT / "cet_sprint" / "resources"
ICON = ROOT / "packaging" / ("app.icns" if sys.platform == "darwin" else "app.ico")

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(RESOURCES), "cet_sprint/resources")],
    hiddenimports=[
        "PySide6.QtMultimedia",
        "PySide6.QtNetwork",
        "PySide6.QtSvg",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtPdf",
        "PySide6.QtQuick",
        "PySide6.QtQml",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# PySide6 wheels can ship a stale duplicate multimedia plugin whose filename
# contains a space and which links to a newer FFmpeg than the bundled Qt.
# Keep only the canonical plugin that matches the shipped libav* libraries.
a.binaries = [item for item in a.binaries if "libffmpegmediaplugin 2" not in item[0]]

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CET Sprint",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON) if ICON.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="CET Sprint",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="CET Sprint.app",
        icon=str(ICON) if ICON.is_file() else None,
        bundle_identifier="com.cetsprint.desktop",
        info_plist={
            "CFBundleName": "CET Sprint",
            "CFBundleDisplayName": "四六级冲刺",
            "CFBundleShortVersionString": "0.2.0",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
        },
    )
