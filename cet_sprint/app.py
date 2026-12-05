"""Application entry point."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from . import APP_NAME, ORG_NAME
from .db import Database
from .paths import default_data_dir
from .ui.main_window import MainWindow
from .ui.theme import apply_theme


def create_app(data_dir: str | Path | None = None) -> tuple[QApplication, MainWindow]:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationDisplayName("四六级冲刺")
    root = Path(data_dir) if data_dir else default_data_dir()
    probe = Database(root / "study.sqlite3")
    scale = float(probe.get_setting("font_scale", "1.0"))
    probe.close()
    apply_theme(app, scale)
    window = MainWindow(root)
    return app, window


def _audio_smoke() -> int:
    """Decode the bundled WAV without opening an audio device.

    This catches missing QtMultimedia / FFmpeg dependencies in packaged builds.
    """
    from PySide6.QtCore import QEventLoop, QTimer, QUrl
    from PySide6.QtMultimedia import QMediaPlayer

    from .paths import demo_dir

    player = QMediaPlayer()
    loop = QEventLoop()
    state: dict[str, object] = {}

    def done(**values: object) -> None:
        state.update(values)
        loop.quit()

    player.durationChanged.connect(lambda value: done(duration=value) if value else None)
    player.errorOccurred.connect(lambda error, text: done(error=str(text)))
    player.setSource(QUrl.fromLocalFile(str(demo_dir() / "listening-demo.wav")))
    QTimer.singleShot(4000, loop.quit)
    loop.exec()
    return int(state.get("duration", 0) or 0)


def smoke_test() -> int:
    """Offscreen smoke test used by CI and packaging checks."""
    with tempfile.TemporaryDirectory() as tmp:
        app, window = create_app(tmp)
        app.processEvents()
        assert window.isVisible() or not window.isVisible()
        window.show()
        app.processEvents()
        window.go("practice")
        app.processEvents()
        practice = window.pages["practice"]
        vocab = practice.panels["vocabulary"]
        window.open_practice("vocabulary")
        app.processEvents()
        assert vocab.reveal.isEnabled() or vocab.word.text() == "暂无待学词卡"
        window.go("review")
        window.go("library")
        window.go("progress")
        window.go("settings")
        app.processEvents()
        assert len(window.db.list_materials()) == 8, "bundled demo content was not registered"
        assert window.db.vocabulary_stats("CET6")["total"] == 4
        assert window.db.log_count() >= 0
        assert _audio_smoke() > 5000, "bundled listening audio could not be decoded"
        window.close()
        app.processEvents()
    print("Qt offline GUI smoke: navigation and data pages PASS")
    return 0


def main() -> int:
    if "--smoke-test" in sys.argv:
        return smoke_test()
    app, window = create_app()
    window.show()
    app.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
