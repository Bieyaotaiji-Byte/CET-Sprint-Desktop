# -*- mode: python ; coding: utf-8 -*-
"""Cross-platform PyInstaller spec for CET Sprint.

Build with::

    pyinstaller --noconfirm --clean packaging/cet_sprint.spec

Outputs:
  macOS   dist/CET Sprint.app
  Windows dist/CET Sprint/CET Sprint.exe
  Linux   dist/CET Sprint/CET Sprint
"""
import importlib.metadata
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
RESOURCES = ROOT / "cet_sprint" / "resources"
ICON = ROOT / "packaging" / ("app.icns" if sys.platform == "darwin" else "app.ico")


def _dependency_license_datas() -> list[tuple[str, str]]:
    """Bundle verbatim license texts strictly for fsrs and typing_extensions."""
    entries: list[tuple[str, str]] = []
    for dist_name in ("fsrs", "typing_extensions"):
        dist = importlib.metadata.distribution(dist_name)
        found: list[Path] = []
        for rel in dist.files or ():
            parts = Path(str(rel)).parts
            if not parts or not parts[0].endswith(".dist-info"):
                continue
            if Path(str(rel)).name.upper().startswith(("LICENSE", "COPYING")):
                src = Path(dist.locate_file(rel))
                if src.is_file():
                    found.append(src)
        if not found:
            raise FileNotFoundError(
                f"Missing verbatim LICENSE file in installed distribution: {dist_name}"
            )
        for src in sorted(set(found)):
            entries.append((str(src), f"licenses/{dist_name}"))
    return entries


a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(RESOURCES), "cet_sprint/resources"), *_dependency_license_datas()],
    hiddenimports=[
        "PySide6.QtMultimedia",
        "PySide6.QtNetwork",
        "PySide6.QtSvg",
        "fsrs",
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
