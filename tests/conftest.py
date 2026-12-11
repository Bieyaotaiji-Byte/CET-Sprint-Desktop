"""Shared test setup: headless Qt and isolated data directories."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.*=false")


def _stage_clean_qt_plugins() -> None:
    """Some managed macOS homes mark PySide6 plugin files hidden (UF_HIDDEN).

    Qt's factory loader skips hidden files, so copy the plugin tree into a
    clean temporary directory before pytest-qt creates QApplication.
    """
    import shutil
    import tempfile

    import PySide6

    source = Path(PySide6.__file__).resolve().parent / "Qt" / "plugins"
    target = Path(tempfile.mkdtemp(prefix="cet-qt-plugins-"))
    shutil.copytree(source, target, dirs_exist_ok=True, copy_function=shutil.copyfile)
    if hasattr(os, "chflags"):
        for root, dirs, files in os.walk(target):
            for name in [""] + dirs + files:
                try:
                    os.chflags(Path(root) / name if name else root, 0)
                except OSError:
                    pass
    os.environ.setdefault("QT_QPA_PLATFORM_PLUGIN_PATH", str(target / "platforms"))
    os.environ.setdefault("QT_PLUGIN_PATH", str(target))


if sys.platform == "darwin":
    _stage_clean_qt_plugins()

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cet_sprint.db import Database  # noqa: E402


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "study.sqlite3")
    yield database
    database.close()


@pytest.fixture()
def demo_dir():
    return ROOT / "cet_sprint" / "resources" / "demo"
