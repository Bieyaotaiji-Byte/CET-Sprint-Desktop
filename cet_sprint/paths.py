"""Filesystem locations for the desktop application."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths


def resource_root() -> Path:
    """Return the directory holding bundled demo content.

    PyInstaller one-file/one-dir builds unpack data into ``sys._MEIPASS``.
    """
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "cet_sprint" / "resources"
    return Path(__file__).resolve().parent / "resources"


def demo_dir() -> Path:
    return resource_root() / "demo"


def default_data_dir() -> Path:
    override = os.environ.get("CET_SPRINT_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    location = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    if not location:
        location = str(Path.home() / ".cet_sprint")
    return Path(location)


def ensure_data_dirs(root: Path) -> dict[str, Path]:
    root = Path(root)
    dirs = {
        "root": root,
        "content": root / "content",
        "backups": root / "backups",
        "logs": root / "logs",
    }
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return dirs


def app_icon_path() -> Path:
    return resource_root() / "app.png"
