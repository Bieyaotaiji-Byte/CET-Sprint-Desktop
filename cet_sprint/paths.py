"""Filesystem locations for the desktop application."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths

from . import APP_NAME

ACTIVE_ROOT_FILE = ".active_data_root"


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


def _has_user_db(directory: Path) -> bool:
    return (directory / "study.sqlite3").is_file() or (directory / "listening.sqlite3").is_file()


def _canonical_app_dir(path: Path) -> Path:
    if path.name == APP_NAME and path.parent.name == APP_NAME:
        return path.parent
    return path


def read_active_data_root(canonical: Path) -> str:
    marker = Path(canonical) / ACTIVE_ROOT_FILE
    try:
        value = marker.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return value if value in ("canonical", "nested") else ""


def save_active_data_root(canonical: Path, choice: str) -> Path:
    import tempfile

    if choice not in ("canonical", "nested"):
        raise ValueError("choice must be 'canonical' or 'nested'")
    canonical = Path(canonical)
    canonical.mkdir(parents=True, exist_ok=True)
    target = canonical / ACTIVE_ROOT_FILE
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(canonical),
            prefix=f"{ACTIVE_ROOT_FILE}.",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(choice + "\n")
            handle.flush()
        os.replace(tmp_path, target)
    except BaseException:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return canonical / APP_NAME if choice == "nested" else canonical


def dual_data_roots(data_dir: Path | None = None) -> tuple[Path, Path] | None:
    if data_dir is None:
        if os.environ.get("CET_SPRINT_DATA_DIR"):
            return None
        location = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
        if not location:
            location = str(Path.home() / ".cet_sprint")
        base = Path(location)
    else:
        base = Path(data_dir)
    canonical = _canonical_app_dir(base)
    if canonical.name != APP_NAME:
        return None
    nested = canonical / APP_NAME
    if _has_user_db(canonical) and _has_user_db(nested):
        return (canonical, nested)
    return None


def default_data_dir() -> Path:
    override = os.environ.get("CET_SPRINT_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    location = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    if not location:
        location = str(Path.home() / ".cet_sprint")
    canonical = _canonical_app_dir(Path(location))
    nested = canonical / APP_NAME
    has_canonical = _has_user_db(canonical)
    has_nested = _has_user_db(nested)
    if has_canonical and has_nested:
        return nested if read_active_data_root(canonical) == "nested" else canonical
    if not has_canonical and has_nested:
        return nested
    return canonical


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
