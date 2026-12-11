"""Qt UI smoke tests. Run headlessly through QT_QPA_PLATFORM=offscreen."""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from cet_sprint.ui.components import ElidedLabel
from cet_sprint.ui.main_window import MainWindow
from cet_sprint.ui.theme import apply_theme


def test_main_window_navigation_and_demo_seed(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(200)

    assert window.windowTitle().startswith("四六级冲刺")
    assert window.db.get_setting("demo_seeded") == "1"
    assert len(window.db.list_materials()) == 8
    assert window.db.vocabulary_stats("CET6")["total"] == 4

    for page in ("today", "practice", "review", "library", "progress", "settings"):
        window.go(page)
        qtbot.wait(20)
        assert window.stack.currentWidget() is window.pages[page]
        assert window.nav_buttons[page].isChecked()

    window.level_combo.setCurrentText("CET4")
    qtbot.wait(20)
    assert window.level == "CET4"
    assert window.db.get_setting("level") == "CET4"
    window.close()


def test_reading_open_shows_split_view(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(200)
    window.open_material("reading", "reading-quiet-boredom", mode="strict")
    qtbot.wait(50)
    panel = window.pages["practice"].panels["reading"]
    assert panel.material["title"] == "The Quiet Power of Boredom"
    assert panel.stack.currentWidget() is panel.session_page
    assert panel.splitter.count() == 2
    assert panel.session.mode == "strict"
    assert panel.session.attempt_id
    window.close()


def test_listening_hints_are_visible_from_the_first_second(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(200)
    window.open_material("listening", "listening-urban-trees", mode="assisted")
    qtbot.wait(50)
    panel = window.pages["practice"].panels["listening"]
    first = panel.blocks[0]
    assert panel.material["title"] == "Why Cities Need More Trees"
    assert first.hint_badge.isVisible()
    assert first.hint_line.isVisible()
    assert "why do cities need more trees" in first.hint_line.text()
    window.close()


def test_translation_and_writing_layouts_keep_content_readable(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.resize(1180, 820)
    window.show()
    qtbot.wait(200)

    window.open_material("translation", "translation-city-study", mode="assisted")
    qtbot.wait(50)
    translation = window.pages["practice"].panels["translation"]
    assert translation.source_label.wordWrap()
    assert translation.source_card.width() >= 300
    assert len(translation.checkboxes) == 5
    qtbot.mouseClick(translation.checkboxes[0].text_label, Qt.MouseButton.LeftButton)
    assert translation.checkboxes[0].isChecked()

    window.open_material("writing", "writing-failure-learning", mode="assisted")
    qtbot.wait(50)
    writing = window.pages["practice"].panels["writing"]
    assert writing.side_scroll.widget() is writing.side
    assert writing.side.height() >= writing.side_scroll.viewport().height()
    window.close()


def test_small_window_reflows_dense_pages(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.resize(900, 620)
    window.show()
    qtbot.wait(200)

    window.go("today")
    qtbot.wait(30)
    assert window.pages["today"]._metric_columns == 2

    window.go("progress")
    qtbot.wait(30)
    progress = window.pages["progress"]
    assert progress._metric_columns == 2
    assert progress._table_columns == 1

    window.go("library")
    qtbot.wait(30)
    assert window.pages["library"]._import_columns == 3
    window.close()


def test_reading_switches_to_single_column_in_narrow_window(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.resize(900, 620)
    window.show()
    qtbot.wait(200)
    assert window.minimumWidth() >= 900
    window.open_material("reading", "reading-quiet-boredom", mode="assisted")
    qtbot.wait(50)
    panel = window.pages["practice"].panels["reading"]
    assert panel._narrow
    assert not panel.single_toggle.isEnabled()
    assert panel.pane_toggle.isVisible()
    assert not panel.passage.isVisible()
    qtbot.mouseClick(panel.pane_toggle, Qt.MouseButton.LeftButton)
    assert panel.passage.isVisible()
    assert not panel.qscroll.isVisible()
    window.close()


def test_settings_change_is_persisted(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    window.set_exam_date("2027-01-09")
    window.set_daily_minutes(45)
    assert window.db.get_setting("exam_date") == "2027-01-09"
    assert window.db.get_setting("daily_minutes") == "45"
    window.close()


def _write_wav(path, seconds: int) -> None:
    import wave

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x00\x00" * (8000 * seconds))


def test_same_60s_url_reopen_strict_assisted_preserves_52s_draft_and_explicit_zero(qtbot, tmp_path):
    from PySide6.QtCore import QUrl
    from PySide6.QtMultimedia import QMediaPlayer

    wav60 = tmp_path / "long60.wav"
    _write_wav(wav60, 60)
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    window.db.upsert_material(
        {
            "id": "mat-long60",
            "kind": "listening",
            "level": "CET6",
            "title": "Long 60s Synthetic",
            "audio_path": str(wav60),
            "duration_ms": 60000,
            "questions": [
                {"id": "lq1", "ordinal": 0, "prompt": "Q1", "choices": ["A", "B"], "correct": 1, "explanation": "ok"}
            ],
        }
    )
    aid = window.db.create_attempt("mat-long60", "listening", "assisted", "CET6", 1)
    window.db.save_draft(aid, {"answers": {"0": 1}, "position_ms": 52000, "text": "", "current_index": 0})
    panel = window.pages["practice"].panels["listening"]
    expected_url = QUrl.fromLocalFile(str(wav60))

    # Open in assisted mode, then reopen the exact same 60s URL with strict mode request.
    window.open_material("listening", "mat-long60", mode="assisted")
    qtbot.waitUntil(
        lambda: panel.player is not None
        and panel.player.source() == expected_url
        and panel.player.mediaStatus() == QMediaPlayer.MediaStatus.LoadedMedia
        and panel.player.isSeekable()
        and panel.player.position() == 52000,
        timeout=4000,
    )
    assert panel.slider.value() == 52000
    assert not panel.player.isPlaying()

    window.open_material("listening", "mat-long60", mode="strict")
    qtbot.waitUntil(
        lambda: panel.player is not None
        and panel.player.source() == expected_url
        and panel.player.mediaStatus() == QMediaPlayer.MediaStatus.LoadedMedia
        and panel.player.isSeekable()
        and panel.player.position() == 52000,
        timeout=4000,
    )
    assert panel.slider.value() == 52000
    assert not panel.player.isPlaying()

    # Late 0 positionChanged when stopped must not wipe the 52s draft.
    panel._position_changed(0)
    panel._save()
    assert panel.session.position_ms == 52000
    assert window.db.unfinished_attempt("mat-long60") is not None

    # Explicit user seek to 0 in assisted mode must still reset to 0 and persist.
    panel.mode = "assisted"
    panel._configure_mode()
    panel._seek(0)
    assert panel.player.position() == 0
    assert panel.slider.value() == 0
    assert panel.session.position_ms == 0
    window.close()


def test_bad_audio_then_valid_deck_restores_controls_and_ignores_late_old_error(qtbot, tmp_path):
    from PySide6.QtCore import QUrl
    from PySide6.QtMultimedia import QMediaPlayer

    bad_ogg = tmp_path / "bad.ogg"
    bad_ogg.write_bytes(b"not a valid ogg stream")
    valid_wav = tmp_path / "valid10.wav"
    _write_wav(valid_wav, 10)

    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    window.db.upsert_material(
        {
            "id": "mat-bad",
            "kind": "listening",
            "level": "CET6",
            "title": "Bad Audio",
            "audio_path": str(bad_ogg),
            "duration_ms": 10000,
            "questions": [
                {"id": "bq1", "ordinal": 0, "prompt": "BQ1", "choices": ["A", "B"], "correct": 0, "explanation": "ok"}
            ],
        }
    )
    window.db.upsert_material(
        {
            "id": "mat-good",
            "kind": "listening",
            "level": "CET6",
            "title": "Good Audio",
            "audio_path": str(valid_wav),
            "duration_ms": 10000,
            "questions": [
                {"id": "gq1", "ordinal": 0, "prompt": "GQ1", "choices": ["A", "B"], "correct": 1, "explanation": "ok"}
            ],
        }
    )
    panel = window.pages["practice"].panels["listening"]
    window.open_material("listening", "mat-bad", mode="assisted")
    qtbot.waitUntil(lambda: panel.audio_error, timeout=4000)
    assert not panel.play_button.isEnabled()
    assert not panel.submit_button.isEnabled()

    # Opening a valid pack restores controls and loads media cleanly.
    expected_url = QUrl.fromLocalFile(str(valid_wav))
    window.open_material("listening", "mat-good", mode="assisted")
    qtbot.waitUntil(
        lambda: panel.player is not None
        and panel.player.source() == expected_url
        and panel.player.mediaStatus() == QMediaPlayer.MediaStatus.LoadedMedia
        and panel.player.isSeekable(),
        timeout=4000,
    )
    assert not panel.audio_error
    assert panel.play_button.isEnabled()
    assert panel.submit_button.isEnabled()

    # A late stale error callback from the previous bad audio must not lock the new valid deck.
    panel._audio_error(QMediaPlayer.Error.ResourceError, "late stale error")
    assert not panel.audio_error
    assert panel.play_button.isEnabled()
    assert panel.submit_button.isEnabled()

    # Rule-compliant submission works normally.
    panel.blocks[0].group.button(1).click()
    panel.submit_button.click()
    assert panel.review_mode
    latest = window.db.latest_completed_attempt("mat-good")
    assert latest is not None
    assert int(latest["score"]) == 1
    window.close()


def test_dual_root_settings_notice_and_lossless_switch(qtbot, tmp_path, monkeypatch):
    from cet_sprint.db import Database
    from cet_sprint.paths import default_data_dir

    from PySide6.QtCore import QStandardPaths

    app_root = tmp_path / "app_root"
    canonical = app_root / "CET Sprint"
    nested = canonical / "CET Sprint"
    canonical.mkdir(parents=True)
    nested.mkdir(parents=True)
    monkeypatch.setattr(QStandardPaths, "writableLocation", lambda _loc: str(canonical))
    monkeypatch.delenv("CET_SPRINT_DATA_DIR", raising=False)

    db_can = Database(canonical / "study.sqlite3")
    db_can.ingest_cards("level\tword\tipa\tgloss_line\tsource\nCET6\tcanword\t\t单层词\t自编\n")
    db_can.close()

    db_nes = Database(nested / "study.sqlite3")
    db_nes.ingest_cards("level\tword\tipa\tgloss_line\tsource\nCET6\tnesword\t\t双层词\t自编\n")
    db_nes.conn.execute(
        "UPDATE cards SET sentence=?, material_id=? WHERE word='nesword'",
        ("Keep sentence intact.", "reading-quiet-boredom"),
    )
    db_nes.conn.commit()
    db_nes.save_reading_progress("reading-quiet-boredom", 2, 580, 150, 0)
    db_nes.close()

    window = MainWindow(canonical)
    qtbot.addWidget(window)
    window.show()
    window.go("settings")
    qtbot.wait(50)
    settings = window.pages["settings"]
    assert settings.dual_notice.isVisible()
    assert settings.switch_root_button.isVisible()
    assert window.data_dir == canonical

    settings.switch_root_button.click()
    qtbot.wait(50)
    assert window.data_dir == nested
    assert default_data_dir() == nested
    card = [r for r in window.db.cards("CET6", now=10**10) if r["word"] == "nesword"][0]
    assert card["sentence"] == "Keep sentence intact."
    assert card["material_id"] == "reading-quiet-boredom"
    assert window.db.reading_progress("reading-quiet-boredom")["last_question"] == 2
    window.close()


def test_dual_root_startup_cancel_and_explicit_choice(tmp_path, monkeypatch):
    import hashlib
    import sqlite3
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QLabel, QMessageBox
    import cet_sprint.app as app_mod
    from cet_sprint.db import Database
    from cet_sprint.paths import ACTIVE_ROOT_FILE, read_active_data_root

    app_root = tmp_path / "app_root"
    canonical = app_root / "CET Sprint"
    nested = canonical / "CET Sprint"
    canonical.mkdir(parents=True)
    nested.mkdir(parents=True)
    monkeypatch.setattr(QStandardPaths, "writableLocation", lambda _loc: str(canonical))
    monkeypatch.delenv("CET_SPRINT_DATA_DIR", raising=False)

    db_can = Database(canonical / "study.sqlite3")
    db_can.close()
    db_nes = Database(nested / "study.sqlite3")
    db_nes.close()

    can_sha = hashlib.sha256((canonical / "study.sqlite3").read_bytes()).hexdigest()
    nes_sha = hashlib.sha256((nested / "study.sqlite3").read_bytes()).hexdigest()

    # 1) Closing / pressing Escape / clicking Cancel must exit cleanly without writing marker or opening any DB.
    for mode in ("close_none", "cancel_button"):
        opened = []
        orig_db = app_mod.Database

        def _spy_db(path):
            opened.append(path)
            return orig_db(path)

        def _fake_exec(self):
            if mode == "cancel_button":
                for btn in self.buttons():
                    if self.buttonRole(btn) == QMessageBox.ButtonRole.RejectRole:
                        btn.click()
                        break
            return 0

        monkeypatch.setattr(app_mod, "Database", _spy_db)
        monkeypatch.setattr(QMessageBox, "exec", _fake_exec)
        _app, window = app_mod.create_app(prompt_dual_root=True)
        assert window is None
        assert opened == []
        assert not (canonical / ACTIVE_ROOT_FILE).exists()
        assert hashlib.sha256((canonical / "study.sqlite3").read_bytes()).hexdigest() == can_sha
        assert hashlib.sha256((nested / "study.sqlite3").read_bytes()).hexdigest() == nes_sha
        monkeypatch.setattr(app_mod, "Database", orig_db)

    # 2) Explicit choice that fails to open SQLite shows clear error, exits cleanly, and writes NO marker.
    def _pick_nested(self):
        for btn in self.buttons():
            if "双层" in btn.text():
                btn.click()
                break
        return 0

    alerts = []
    monkeypatch.setattr(QMessageBox, "exec", _pick_nested)
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, title, text: alerts.append(("critical", title, text)))
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: alerts.append(("warning", title, text)))
    orig_db = app_mod.Database

    def _fail_db(_path):
        raise sqlite3.OperationalError("simulated unreadable db")

    monkeypatch.setattr(app_mod, "Database", _fail_db)
    try:
        _app, window = app_mod.create_app(prompt_dual_root=True)
        assert window is None
        assert len(alerts) == 1 and alerts[0][0] == "critical"
        assert not (canonical / ACTIVE_ROOT_FILE).exists()
    finally:
        monkeypatch.setattr(app_mod, "Database", orig_db)

    # 2b) Marker write failure closes window, shows warning, exits cleanly, and leaves NO marker.
    orig_save = app_mod.save_active_data_root
    monkeypatch.setattr(app_mod, "save_active_data_root", lambda _c, _ch: (_ for _ in ()).throw(PermissionError("marker denied")))
    try:
        _app, window = app_mod.create_app(prompt_dual_root=True)
        assert window is None
        assert len(alerts) == 2 and alerts[1][0] == "warning"
        assert not (canonical / ACTIVE_ROOT_FILE).exists()
    finally:
        monkeypatch.setattr(app_mod, "save_active_data_root", orig_save)

    # 3) Explicit choice that opens cleanly persists .active_data_root after opening.
    _app, window = app_mod.create_app(prompt_dual_root=True)
    assert window is not None
    try:
        assert window.data_dir == nested
        assert read_active_data_root(canonical) == "nested"
    finally:
        window.close()


def test_switch_data_root_failures_preserve_current_db_draft_and_marker(qtbot, tmp_path, monkeypatch):
    import sqlite3
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QMessageBox
    import cet_sprint.ui.main_window as mw_mod
    from cet_sprint.db import Database
    from cet_sprint.paths import ACTIVE_ROOT_FILE

    app_root = tmp_path / "app_root"
    canonical = app_root / "CET Sprint"
    nested = canonical / "CET Sprint"
    canonical.mkdir(parents=True)
    nested.mkdir(parents=True)
    monkeypatch.setattr(QStandardPaths, "writableLocation", lambda _loc: str(canonical))
    monkeypatch.delenv("CET_SPRINT_DATA_DIR", raising=False)

    wav10 = canonical / "clip10.wav"
    _write_wav(wav10, 10)
    db_can = Database(canonical / "study.sqlite3")
    db_can.close()
    db_nes = Database(nested / "study.sqlite3")
    db_nes.close()

    window = MainWindow(canonical)
    qtbot.addWidget(window)
    window.show()
    window.db.upsert_material(
        {
            "id": "mat-keep",
            "kind": "listening",
            "level": "CET6",
            "title": "Keep Draft",
            "audio_path": str(wav10),
            "duration_ms": 10000,
            "questions": [
                {"id": "kq1", "ordinal": 0, "prompt": "Q1", "choices": ["A", "B"], "correct": 1, "explanation": "ok"}
            ],
        }
    )
    aid = window.db.create_attempt("mat-keep", "listening", "assisted", "CET6", 1)
    window.db.save_draft(aid, {"answers": {"0": 1}, "position_ms": 7000, "text": "", "current_index": 0})
    window.open_material("listening", "mat-keep", mode="assisted")
    qtbot.wait(80)

    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: warnings.append((title, text)))

    # A) Target dir unwritable (OSError)
    orig_ensure = mw_mod.ensure_data_dirs
    monkeypatch.setattr(mw_mod, "ensure_data_dirs", lambda _p: (_ for _ in ()).throw(PermissionError("read-only dir")))
    assert window.switch_data_root(nested) is False
    monkeypatch.setattr(mw_mod, "ensure_data_dirs", orig_ensure)

    # B) Target SQLite fails to open / write (sqlite3.Error)
    orig_db_cls = mw_mod.Database
    monkeypatch.setattr(mw_mod, "Database", lambda _p: (_ for _ in ()).throw(sqlite3.OperationalError("readonly db")))
    assert window.switch_data_root(nested) is False
    monkeypatch.setattr(mw_mod, "Database", orig_db_cls)

    # C) Saving .active_data_root marker fails (OSError)
    orig_save = mw_mod.save_active_data_root
    monkeypatch.setattr(mw_mod, "save_active_data_root", lambda _c, _ch: (_ for _ in ()).throw(PermissionError("marker denied")))
    assert window.switch_data_root(nested) is False
    monkeypatch.setattr(mw_mod, "save_active_data_root", orig_save)

    assert len(warnings) == 3
    assert window.data_dir == canonical
    assert not (canonical / ACTIVE_ROOT_FILE).exists()
    # Original DB connection remains open & writable, and listening draft is intact.
    window.db.set_setting("still_writable", "yes")
    assert window.db.get_setting("still_writable") == "yes"
    unfinished = window.db.unfinished_attempt("mat-keep")
    assert unfinished is not None
    assert window.pages["practice"].panels["listening"].session.position_ms == 7000
    window.close()


def test_switch_data_root_active_sessions_isolated_and_flush_failure_aborts(qtbot, tmp_path, monkeypatch):
    import sqlite3
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QMessageBox
    from cet_sprint.db import Database
    from cet_sprint.paths import ACTIVE_ROOT_FILE

    app_root = tmp_path / "app_root"
    canonical = app_root / "CET Sprint"
    nested = canonical / "CET Sprint"
    canonical.mkdir(parents=True)
    nested.mkdir(parents=True)
    monkeypatch.setattr(QStandardPaths, "writableLocation", lambda _loc: str(canonical))
    monkeypatch.delenv("CET_SPRINT_DATA_DIR", raising=False)

    # Seed nested with an empty valid DB first (demo materials will be seeded only when opened).
    db_nes = Database(nested / "study.sqlite3")
    db_nes.close()

    window = MainWindow(canonical)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)

    # Open active sessions in ALL four practice panels on canonical.
    window.open_material("listening", "listening-urban-trees", mode="assisted")
    qtbot.wait(80)
    listening = window.pages["practice"].panels["listening"]
    listening.blocks[0].group.button(0).click()
    assert listening.session is not None and listening._save_timer.isActive()

    window.open_material("reading", "reading-quiet-boredom", mode="assisted")
    qtbot.wait(50)
    reading = window.pages["practice"].panels["reading"]
    reading.session.select(0, 1)

    window.open_material("writing", "writing-failure-learning", mode="assisted")
    qtbot.wait(50)
    writing = window.pages["practice"].panels["writing"]
    writing.editor.setPlainText("Canonical writing draft.")
    assert writing._timer.isActive() and writing._save_timer.isActive()

    window.open_material("translation", "translation-city-study", mode="assisted")
    qtbot.wait(50)
    translation = window.pages["practice"].panels["translation"]
    translation.editor.setPlainText("Canonical translation draft.")
    assert translation._timer.isActive() and translation._save_timer.isActive()

    # 1) Flush failure while saving old drafts must abort switch and keep old DB/sessions usable.
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: warnings.append((title, text)))
    orig_lis_save = listening.session.save
    monkeypatch.setattr(listening.session, "save", lambda *a, **kw: (_ for _ in ()).throw(sqlite3.OperationalError("disk full")))
    assert window.switch_data_root(nested) is False
    monkeypatch.setattr(listening.session, "save", orig_lis_save)
    assert len(warnings) == 1
    assert window.data_dir == canonical
    assert listening.session is not None
    assert not (canonical / ACTIVE_ROOT_FILE).exists()

    # 2) Successful switch flushes old drafts to canonical, resets all 4 panels/timers, and prevents cross-write to nested.
    assert window.switch_data_root(nested) is True
    assert window.data_dir == nested
    for panel in (listening, reading, writing, translation):
        assert panel.session is None
        assert panel.material is None
        assert not panel._save_timer.isActive()
        assert panel.stack.currentWidget() is panel.list_page
    assert not writing._timer.isActive()
    assert not translation._timer.isActive()

    # Calling listening._save() after switch must NOT raise sqlite3.ProgrammingError.
    listening._save()

    # Old drafts exist in canonical, and nested has ZERO cross-written drafts from canonical.
    with Database(canonical / "study.sqlite3") as check_can:
        assert check_can.unfinished_attempt("listening-urban-trees") is not None
        assert check_can.unfinished_attempt("reading-quiet-boredom") is not None
        assert check_can.unfinished_attempt("writing-failure-learning") is not None
        assert check_can.unfinished_attempt("translation-city-study") is not None
    assert window.db.unfinished_attempt("listening-urban-trees") is None
    assert window.db.unfinished_attempt("reading-quiet-boredom") is None
    assert window.db.unfinished_attempt("writing-failure-learning") is None
    assert window.db.unfinished_attempt("translation-city-study") is None

    # 3) Next listening session on nested works, saves cleanly, and closing window raises no error.
    window._load_demo()
    window.open_material("listening", "listening-urban-trees", mode="assisted")
    qtbot.wait(80)
    assert listening.session is not None
    listening.blocks[0].group.button(1).click()
    listening._save()
    assert window.db.unfinished_attempt("listening-urban-trees") is not None
    window.close()


def test_writing_strict_resume_unrated_zero_rubric_cross_prompt_and_history(qtbot, tmp_path, monkeypatch):
    import json
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox, QPushButton

    data_dir = tmp_path / "writing-data"
    win1 = MainWindow(data_dir)
    qtbot.addWidget(win1)
    win1.show()

    # Add a second synthetic CET6 writing material for cross-prompt isolation checks.
    win1.db.upsert_material(
        {
            "id": "writing-synth-b",
            "kind": "original",
            "material_type": "writing",
            "level": "CET6",
            "title": "Synthetic Prompt B",
            "prompt": "Write a short reflection on independent study.",
            "minutes": 25,
            "min_words": 120,
            "outline": ["Point 1", "Point 2"],
            "rubric": ["任务完成", "组织连贯", "语言准确"],
            "sample": "Original synthetic sample B.",
            "source": "Synthetic",
            "license": "test",
        }
    )

    # 1) Strict mode: pre-submit hides outline/sample/rubric, keeps words & timer visible.
    win1.open_material("writing", "writing-failure-learning", mode="strict")
    qtbot.wait(50)
    wp1 = win1.pages["practice"].panels["writing"]
    assert wp1.mode == "strict"
    assert wp1.mode_badge.text() == "严格模式"
    assert not wp1.side.isVisible()
    assert not wp1.sample_card.isVisible()
    assert wp1.outline.text() == ""
    assert wp1.words.isVisible()
    assert wp1.timer_label.isVisible()
    wp1.editor.setPlainText("Failure exposes concrete gaps that comfortable success hides.")
    assert wp1.words.text() == "8 词"
    wp1._save()
    strict_aid = wp1.session.attempt_id

    # Seed an assisted draft on Prompt B as well.
    wp1._close()
    win1.open_material("writing", "writing-synth-b", mode="assisted")
    qtbot.wait(50)
    wp1.editor.setPlainText("Independent study requires honest tracking.")
    wp1._save()
    assisted_aid = wp1.session.attempt_id
    wp1._close()
    win1.close()

    # 2) Reopen app on same SQLite, click "继续草稿" in writing list for strict & assisted drafts.
    win2 = MainWindow(data_dir)
    qtbot.addWidget(win2)
    win2.show()
    win2.open_practice("writing")
    wp2 = win2.pages["practice"].panels["writing"]
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qtbot.wait(50)

    draft_btns = [b for b in wp2.list_body.findChildren(QPushButton) if b.text() == "继续草稿"]
    assert len(draft_btns) == 2
    assert not [b for b in wp2.list_body.findChildren(QPushButton) if b.text() == "提交草稿"]

    # Click the card for writing-failure-learning (find card containing its title).
    strict_btn = None
    assisted_btn = None
    for card in wp2.list_body.findChildren(QPushButton):
        if card.text() != "继续草稿":
            continue
        parent_texts = " ".join(lbl.text() for lbl in card.parentWidget().findChildren(type(wp2.title)))
        if "Learning from Failure" in parent_texts:
            strict_btn = card
        elif "Synthetic Prompt B" in parent_texts:
            assisted_btn = card
    assert strict_btn is not None and assisted_btn is not None

    # Resume assisted draft via list button.
    assisted_btn.click()
    qtbot.wait(50)
    assert wp2.session.attempt_id == assisted_aid
    assert wp2.mode == "assisted"
    assert wp2.mode_badge.text() == "训练模式"
    assert wp2.side.isVisible()
    assert all(c.currentData() is None for c in wp2.scores)
    wp2._close()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qtbot.wait(30)

    # Re-locate strict button after refresh and resume strict draft via list button.
    strict_btn = next(
        b for b in wp2.list_body.findChildren(QPushButton)
        if b.text() == "继续草稿"
        and "Learning from Failure" in " ".join(lbl.text() for lbl in b.parentWidget().findChildren(type(wp2.title)))
    )
    strict_btn.click()
    qtbot.wait(50)
    assert wp2.session.attempt_id == strict_aid
    assert wp2.mode == "strict"
    assert wp2.mode_badge.text() == "严格模式"
    assert not wp2.side.isVisible()
    assert not wp2.sample_card.isVisible()
    assert wp2.outline.text() == ""
    assert wp2.words.isVisible()
    assert wp2.timer_label.isVisible()

    # 3) Cancel submit (< 1 min dialog returns No): draft stays in_progress & editable.
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)
    wp2._submit()
    assert not wp2.review_mode
    assert win2.db.get_attempt(strict_aid)["status"] == "in_progress"
    assert wp2._timer.isActive()

    # 4) Confirm strict submit: stores score=None, total=0, rubric={}, displays "已提交 · 未自评".
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    wp2._submit()
    qtbot.wait(50)
    row = win2.db.get_attempt(strict_aid)
    assert row["status"] == "completed"
    assert row["score"] is None
    assert row["total"] == 0
    assert json.loads(row["draft_json"])["rubric"] == {}
    assert json.loads(row["assistance_json"])["rubric"] == {}
    assert wp2.mode_badge.text() == "已提交 · 未自评"
    assert wp2.side.isVisible()
    assert wp2.sample_card.isVisible()
    assert wp2.save_rubric_button.isVisible()
    assert "练习自评，不折算 CET 报道分" in wp2.rubric_note.text()
    assert all(c.currentData() is None for c in wp2.scores)
    orig_completed_at = row["completed_at"]

    # Progress page displays "未自评" instead of 0.00.
    win2.go("progress")
    qtbot.wait(40)
    prog = win2.pages["progress"]
    writing_cells = [
        prog.kind_table.item(r, 2).text()
        for r in range(prog.kind_table.rowCount())
        if prog.kind_table.item(r, 0).text() == "写作"
    ]
    assert writing_cells == ["未自评"]
    win2.open_practice("writing")

    # 5) Partial rating rejected without DB mutation; explicit 0/0/0 saved; repeated save 4/4/5 works.
    wp2.scores[0].setCurrentIndex(wp2.scores[0].findData(4))
    wp2.scores[1].setCurrentIndex(wp2.scores[1].findData(3))
    assert wp2._save_rubric() is False
    assert win2.db.get_attempt(strict_aid)["score"] is None

    for combo in wp2.scores:
        combo.setCurrentIndex(combo.findData(0))
    assert wp2._save_rubric() is True
    row_zero = win2.db.get_attempt(strict_aid)
    assert row_zero["score"] == 0.0 and row_zero["total"] == 3
    assert row_zero["completed_at"] == orig_completed_at
    assert wp2.mode_badge.text() == "已提交 · 自评 0.00/5"

    for combo, val in zip(wp2.scores, (4, 4, 5)):
        combo.setCurrentIndex(combo.findData(val))
    assert wp2._save_rubric() is True
    row_upd = win2.db.get_attempt(strict_aid)
    assert row_upd["score"] == 4.33 and row_upd["total"] == 3
    assert row_upd["completed_at"] == orig_completed_at
    assert "Failure exposes concrete gaps" in json.loads(row_upd["draft_json"])["text"]

    # 6) Cross-prompt isolation: opening Prompt B resets all rubric combos to "未评分" (None).
    wp2.open("writing-synth-b", attempt_id=assisted_aid, mode="assisted")
    qtbot.wait(40)
    assert all(c.currentData() is None for c in wp2.scores)
    assert not wp2.save_rubric_button.isVisible()

    # 7) Legacy historical completed writing record (3.00/5) opens cleanly in review mode.
    legacy_aid = win2.db.create_attempt("writing-synth-b", "writing", "assisted", "CET6", 3)
    win2.db.save_draft(
        legacy_aid,
        {"answers": {}, "position_ms": 0, "text": "Legacy essay text.", "rubric": {"任务完成": 3, "组织连贯": 3, "语言准确": 3}},
        assistance={"mode": "assisted", "rubric": {"任务完成": 3, "组织连贯": 3, "语言准确": 3}},
    )
    win2.db.submit_attempt(
        legacy_aid, [], score=3.0, total=3, duration_ms=120000,
        assistance={"mode": "assisted", "rubric": {"任务完成": 3, "组织连贯": 3, "语言准确": 3}},
    )
    wp2.open("writing-synth-b", attempt_id=legacy_aid, review=True)
    qtbot.wait(40)
    assert wp2.mode_badge.text() == "已提交 · 自评 3.00/5"
    assert [c.currentData() for c in wp2.scores] == [3, 3, 3]
    assert wp2.editor.toPlainText() == "Legacy essay text."
    win2.close()


def test_writing_submit_status_messages_assisted_full_zero_partial_and_strict(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    window = MainWindow(tmp_path / "writing-status-data")
    qtbot.addWidget(window)
    window.show()
    wp = window.pages["practice"].panels["writing"]

    # 1) Assisted + all 3 filled (4/4/5) -> status confirms self-rating saved with submit.
    window.open_material("writing", "writing-failure-learning", mode="assisted")
    qtbot.wait(40)
    wp.editor.setPlainText("Assisted full rating submission.")
    for combo, val in zip(wp.scores, (4, 4, 5)):
        combo.setCurrentIndex(combo.findData(val))
    wp._submit()
    assert wp.mode_badge.text() == "已提交 · 自评 4.33/5"
    assert "自评 4.33/5 已随提交保存" in wp.status.text()
    assert window.db.get_attempt(wp.session.attempt_id)["score"] == 4.33

    # 2) Assisted + all 3 filled with 0/0/0 -> status confirms 0.00/5 saved with submit.
    wp.open("writing-failure-learning", mode="assisted")
    qtbot.wait(40)
    wp.editor.setPlainText("Assisted all-zero rating submission.")
    for combo in wp.scores:
        combo.setCurrentIndex(combo.findData(0))
    wp._submit()
    assert wp.mode_badge.text() == "已提交 · 自评 0.00/5"
    assert "自评 0.00/5 已随提交保存" in wp.status.text()
    assert window.db.get_attempt(wp.session.attempt_id)["score"] == 0.0

    # 3) Assisted + missing 1 (only 2 selected) -> saved unrated (NULL) with unrated guidance status.
    wp.open("writing-failure-learning", mode="assisted")
    qtbot.wait(40)
    wp.editor.setPlainText("Assisted partial rating submission.")
    wp.scores[0].setCurrentIndex(wp.scores[0].findData(4))
    wp.scores[1].setCurrentIndex(wp.scores[1].findData(3))
    wp._submit()
    assert wp.mode_badge.text() == "已提交 · 未自评"
    assert "当前未自评" in wp.status.text()
    assert window.db.get_attempt(wp.session.attempt_id)["score"] is None

    # 4) Strict mode -> pre-submit hides side/sample/outline; submit is unrated with unrated guidance,
    #    and post-submit explicit self-rating still works.
    wp.open("writing-failure-learning", mode="strict")
    qtbot.wait(40)
    assert not wp.side.isVisible()
    assert not wp.sample_card.isVisible()
    assert wp.outline.text() == ""
    wp.editor.setPlainText("Strict submission before post-submit rating.")
    wp._submit()
    assert wp.mode_badge.text() == "已提交 · 未自评"
    assert "当前未自评" in wp.status.text()
    assert window.db.get_attempt(wp.session.attempt_id)["score"] is None
    for combo, val in zip(wp.scores, (3, 4, 5)):
        combo.setCurrentIndex(combo.findData(val))
    assert wp._save_rubric() is True
    assert wp.mode_badge.text() == "已提交 · 自评 4.00/5"
    window.close()


def test_writing_open_rejects_cross_prompt_and_bad_attempt_id_in_review_and_session(qtbot, tmp_path):
    window = MainWindow(tmp_path / "writing-cross-guard")
    qtbot.addWidget(window)
    window.show()
    window.db.upsert_material(
        {
            "id": "writing-guard-b",
            "kind": "original",
            "material_type": "writing",
            "level": "CET6",
            "title": "Guard Prompt B",
            "prompt": "Write about focus.",
            "minutes": 25,
            "min_words": 120,
            "outline": ["Intro", "Body"],
            "rubric": ["任务完成", "组织连贯", "语言准确"],
            "sample": "Sample B.",
            "source": "Synthetic",
            "license": "test",
        }
    )

    from cet_sprint.content import material_from_db
    from cet_sprint.session import PracticeSession

    mat_a = material_from_db(window.db, "writing-failure-learning")
    done_a = PracticeSession(window.db, mat_a, mode="assisted", resume=False)
    done_a.set_text("Secret Prompt A completed text.")
    done_a.submit_text({"任务完成": 4, "组织连贯": 4, "语言准确": 4})

    draft_a = PracticeSession(window.db, mat_a, mode="strict", resume=False)
    draft_a.set_text("Secret Prompt A draft text.")
    draft_a.save()

    wp = window.pages["practice"].panels["writing"]
    attempts_before = window.db.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]

    # 1) Cross-prompt completed ID via review=True (bypasses PracticeSession) must be rejected cleanly.
    wp.open("writing-guard-b", attempt_id=done_a.attempt_id, review=True)
    assert wp.stack.currentWidget() is wp.list_page
    assert wp.session is None and wp.result is None
    assert "不匹配" in wp.status.text()

    # 2) Cross-prompt completed & unfinished IDs via review=False must be rejected without creating rows.
    wp.open("writing-guard-b", attempt_id=done_a.attempt_id, review=False)
    assert wp.stack.currentWidget() is wp.list_page
    assert wp.session is None and wp.result is None
    assert "不匹配" in wp.status.text()

    wp.open("writing-guard-b", attempt_id=draft_a.attempt_id, review=False)
    assert wp.stack.currentWidget() is wp.list_page
    assert wp.session is None and wp.result is None

    # 3) Nonexistent attempt_id in both review=True and review=False rejected without creating rows.
    wp.open("writing-guard-b", attempt_id="missing-id-999", review=True)
    assert wp.stack.currentWidget() is wp.list_page
    assert "不存在" in wp.status.text()
    wp.open("writing-guard-b", attempt_id="missing-id-999", review=False)
    assert wp.stack.currentWidget() is wp.list_page
    assert "不存在" in wp.status.text()

    assert window.db.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == attempts_before

    # 4) Valid same-prompt review & same-prompt unfinished continue still open normally.
    wp.open("writing-failure-learning", attempt_id=done_a.attempt_id, review=True)
    assert wp.stack.currentWidget() is wp.session_page
    assert wp.editor.toPlainText() == "Secret Prompt A completed text."
    assert wp.mode_badge.text() == "已提交 · 自评 4.00/5"

    wp.open("writing-failure-learning", attempt_id=draft_a.attempt_id, review=False)
    assert wp.stack.currentWidget() is wp.session_page
    assert wp.session is not None and wp.session.attempt_id == draft_a.attempt_id
    assert wp.mode == "strict"
    assert wp.editor.toPlainText() == "Secret Prompt A draft text."

def test_listening_restart_unfinished_dual_sets_same_audio_cancel_rollback_and_reopen(
    qtbot, tmp_path, monkeypatch
):
    import json
    import sqlite3
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    audio_path = tmp_path / "shared-60s.wav"
    _write_wav(audio_path, 60)

    def make_set(mat_id: str, title: str) -> dict:
        return {
            "id": mat_id,
            "material_type": "listening",
            "level": "CET6",
            "title": title,
            "source": "Synthetic test",
            "license": "test",
            "revision": "1",
            "audio_path": str(audio_path),
            "duration_ms": 60000,
            "questions": [
                {"id": f"{mat_id}-q1", "ordinal": 0, "prompt": "Q1?", "choices": ["A1", "B1"], "correct": 0},
                {"id": f"{mat_id}-q2", "ordinal": 1, "prompt": "Q2?", "choices": ["A2", "B2"], "correct": 1},
            ],
            "segments": [{"start_ms": 0, "end_ms": 10000, "text": "Synthetic line."}],
        }

    window = MainWindow(tmp_path / "data")
    qtbot.addWidget(window)
    window.show()
    window.db.upsert_material(make_set("listen-a", "Shared Audio Set A"))
    window.db.upsert_material(make_set("listen-b", "Shared Audio Set B"))

    # Seed completed attempt + wrong answer on Set A.
    from cet_sprint.session import PracticeSession
    from cet_sprint.content import material_from_db

    completed_sess = PracticeSession(window.db, material_from_db(window.db, "listen-a"), mode="assisted", resume=False)
    completed_sess.select(0, 0)
    completed_sess.select(1, 0)  # wrong
    completed_sess.submit()
    completed_id = completed_sess.attempt_id

    # Seed unfinished draft on Set B (same audio source) at 31000 ms.
    window.open_material("listening", "listen-b", mode="assisted")
    qtbot.wait(80)
    listening = window.pages["practice"].panels["listening"]
    listening.blocks[0].group.button(1).click()
    listening.session.set_position(31000)
    listening.session.save()
    set_b_attempt_id = listening.session.attempt_id
    listening.reset_session()

    # Open Set A in STRICT mode, answer Q1, save draft at 52000 ms, then reopen to simulate resume.
    window.open_material("listening", "listen-a", mode="strict")
    qtbot.wait(80)
    listening.blocks[0].group.button(0).click()
    listening.session.set_position(52000)
    listening.session.save()
    old_a_attempt_id = listening.session.attempt_id
    listening.reset_session()

    window.open_material("listening", "listen-a", mode="strict")
    qtbot.wait(80)
    assert listening.mode == "strict"
    assert listening.restart_button.isVisible()
    assert listening.session is not None and listening.session.attempt_id == old_a_attempt_id
    assert listening.blocks[0].answer() == 0
    assert listening._effective_position() == 52000

    # 1) Cancel / Esc on confirmation dialog leaves everything unchanged.
    def reject_with_escape(box_self):
        assert box_self.escapeButton() is not None
        assert box_self.defaultButton() is box_self.escapeButton()
        box_self.reject()
        return int(QMessageBox.StandardButton.Cancel)

    monkeypatch.setattr(QMessageBox, "exec", reject_with_escape)
    listening.restart_button.click()
    assert listening.session.attempt_id == old_a_attempt_id
    assert listening.blocks[0].answer() == 0
    assert listening._effective_position() == 52000
    assert listening.mode == "strict"
    assert listening._save_timer.isActive()
    assert json.loads(window.db.get_attempt(old_a_attempt_id)["draft_json"])["position_ms"] == 52000

    # 2) DB failure during restart rolls back, shows clear error, and preserves UI & DB draft.
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: warnings.append((title, text)))

    def accept_restart(box_self):
        for btn in box_self.buttons():
            if btn.text() == "重做本题":
                btn.click()
                return 0
        raise AssertionError("confirm button not found")

    monkeypatch.setattr(QMessageBox, "exec", accept_restart)
    window.db.conn.execute(
        """CREATE TEMP TRIGGER fail_restart_insert
           BEFORE INSERT ON attempts
           BEGIN
               SELECT RAISE(ABORT, 'readonly target');
           END"""
    )
    listening.restart_button.click()
    window.db.conn.execute("DROP TRIGGER temp.fail_restart_insert")
    assert len(warnings) == 1
    assert "保留" in warnings[0][1]
    assert listening.session.attempt_id == old_a_attempt_id
    assert listening.blocks[0].answer() == 0
    assert listening._effective_position() == 52000
    assert listening.mode == "strict"
    assert json.loads(window.db.get_attempt(old_a_attempt_id)["draft_json"])["position_ms"] == 52000

    # 3) Confirmed restart: empty answers, 0ms, no autoplay, strict mode preserved, late signal ignored.
    listening.restart_button.click()
    qtbot.wait(80)
    new_a_attempt_id = listening.session.attempt_id
    assert new_a_attempt_id != old_a_attempt_id
    assert listening.mode == "strict"
    assert listening.session.mode == "strict"
    assert not listening.speed.isEnabled()
    assert not listening.slider.isEnabled()
    assert listening.convert.isVisible()
    assert listening.session.answers == {}
    assert all(block.answer() == -1 for block in listening.blocks)
    assert listening.session.position_ms == 0
    assert listening.slider.value() == 0
    assert listening._last_position == 0
    assert not listening.player.isPlaying()

    # Late stale positionChanged(52000) while not playing must NOT pollute restarted 0ms draft.
    listening._position_changed(52000)
    assert listening.session.position_ms == 0
    assert listening.slider.value() == 0
    assert listening._last_position == 0

    # Completed history on Set A and unfinished draft on Set B remain intact.
    assert window.db.get_attempt(completed_id)["status"] == "completed"
    assert len(window.db.attempt_answers(completed_id)) == 2
    set_b_row = window.db.unfinished_attempt("listen-b")
    assert set_b_row is not None and set_b_row["id"] == set_b_attempt_id
    assert json.loads(set_b_row["draft_json"])["position_ms"] == 31000
    assert json.loads(set_b_row["draft_json"])["answers"] == {"0": 1}

    # 4) Close and reopen Set A: resumes fresh 0ms strict attempt, can answer & save cleanly.
    listening._close()
    window.open_material("listening", "listen-a", mode="strict")
    qtbot.wait(80)
    assert listening.session.attempt_id == new_a_attempt_id
    assert listening.mode == "strict"
    assert listening.session.answers == {}
    assert listening.session.position_ms == 0
    assert not listening.player.isPlaying()
    listening.blocks[1].group.button(1).click()
    listening._save()
    saved_row = window.db.unfinished_attempt("listen-a")
    assert saved_row is not None and saved_row["id"] == new_a_attempt_id
    assert json.loads(saved_row["draft_json"])["answers"] == {"1": 1}
    window.close()


def test_listening_review_seek_bounds_actual_shorter_duration_zero_and_late_signal(qtbot, tmp_path):
    from PySide6.QtCore import QUrl

    wav_2s = tmp_path / "actual-2s.wav"
    wav_10s = tmp_path / "other-10s.wav"
    _write_wav(wav_2s, 2)
    _write_wav(wav_10s, 10)

    # Legacy/historical material with duration_ms=0 (and timestamps beyond actual 2s WAV).
    mat_short = {
        "id": "listen-legacy-short",
        "material_type": "listening",
        "level": "CET6",
        "title": "Legacy Short 2s",
        "source": "Synthetic",
        "license": "test",
        "revision": "1",
        "audio_path": str(wav_2s),
        "duration_ms": 0,
        "segments": [
            {"start_ms": 0, "end_ms": 1000, "text": "Valid opening line."},
            {"start_ms": 5000, "end_ms": 7000, "text": "Out-of-range trailing line."},
        ],
        "questions": [
            {
                "id": "q1",
                "ordinal": 0,
                "prompt": "Q1?",
                "choices": ["A", "B"],
                "correct": 0,
                "explanation": "Opening line confirms A.",
                "evidence": [
                    {"start_ms": 0, "end_ms": 1000, "quote": "Valid opening line."},
                    {"start_ms": 99000, "end_ms": 101000, "quote": "Out of bounds."},
                ],
            }
        ],
    }
    mat_other = {
        "id": "listen-other-10s",
        "material_type": "listening",
        "level": "CET6",
        "title": "Other 10s",
        "source": "Synthetic",
        "license": "test",
        "revision": "1",
        "audio_path": str(wav_10s),
        "duration_ms": 10000,
        "segments": [{"start_ms": 0, "end_ms": 3000, "text": "Ten second clip."}],
        "questions": [
            {"id": "q1", "ordinal": 0, "prompt": "Q?", "choices": ["X", "Y"], "correct": 0}
        ],
    }

    window = MainWindow(tmp_path / "data")
    qtbot.addWidget(window)
    window.show()
    window.db.upsert_material(mat_short)
    window.db.upsert_material(mat_other)

    window.open_material("listening", "listen-legacy-short", mode="assisted")
    listening = window.pages["practice"].panels["listening"]
    qtbot.waitUntil(lambda: listening.player is not None and listening.player.duration() > 0, timeout=4000)

    # Full practice, answering and scoring remain unblocked despite out-of-range stored timestamps.
    listening.blocks[0].group.button(0).click()
    listening._submit()
    qtbot.wait(50)
    html_text = listening.review.toHtml()
    assert "Valid opening line." in html_text
    assert "Out-of-range trailing line." in html_text
    assert "seek:0" in html_text
    assert "seek:99000" not in html_text
    assert "seek:5000" not in html_text

    # Explicitly invoking out-of-range seek anchor must NOT silently jump to tail or start playing.
    listening.player.stop()
    listening.player.setPosition(0)
    listening._anchor(QUrl("seek:99000"))
    assert not listening.player.isPlaying()
    assert listening.player.position() == 0
    assert "超出音频时长" in listening.status.text()

    # Exact counterexample: source ALREADY matches _expected_source, player.duration() == 0,
    # and a queued stale _duration_changed(10000) from a previous source arrives.
    # Must NOT trust the signal arg, must NOT render seek:5000, and review + click stay consistent.
    orig_dur = listening.player.duration
    listening.player.duration = lambda: 0
    assert listening.player.source() == listening._expected_source
    listening._duration_changed(10000)
    assert listening._known_media_duration() == 0
    assert listening.slider.maximum() == 0
    stale_html = listening.review.toHtml()
    assert "Valid opening line." in stale_html
    assert "seek:5000" not in stale_html
    assert "seek:" not in stale_html
    listening._anchor(QUrl("seek:5000"))
    assert "时长未知" in listening.status.text()
    assert not listening.player.isPlaying()

    # Once real player.duration() becomes positive again, review re-enables only in-range seek links.
    listening.player.duration = orig_dur
    listening._duration_changed(listening.player.duration())
    assert listening._known_media_duration() > 0
    restored_html = listening.review.toHtml()
    assert "seek:0" in restored_html
    assert "seek:5000" not in restored_html
    assert "seek:99000" not in restored_html

    # Switching to another source and answering/playing works without regression.
    window.open_material("listening", "listen-other-10s", mode="assisted")
    qtbot.waitUntil(lambda: listening.player.duration() >= 9000, timeout=4000)
    assert listening._known_media_duration() >= 9000
    listening.blocks[0].group.button(0).click()
    listening._save()
    assert window.db.unfinished_attempt("listen-other-10s") is not None
    window.close()


def test_combined_writing_listening_restart_and_bounds_on_shared_db(qtbot, tmp_path, monkeypatch):
    """Combined regression: writing V3 + listening restart + listening bounds on one shared DB."""
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QMessageBox

    wav_2s = tmp_path / "combined-2s.wav"
    _write_wav(wav_2s, 2)

    window = MainWindow(tmp_path / "combined-data")
    qtbot.addWidget(window)
    window.show()

    # Register a legacy duration_ms=0 listening pack with 2s WAV and an out-of-range evidence timestamp.
    window.db.upsert_material(
        {
            "id": "comb-listen-2s",
            "kind": "original",
            "material_type": "listening",
            "level": "CET6",
            "title": "Combined 2s Listening",
            "source": "Synthetic",
            "license": "test",
            "revision": "1",
            "audio_path": str(wav_2s),
            "duration_ms": 0,
            "segments": [
                {"start_ms": 0, "end_ms": 1000, "text": "Opening segment."},
                {"start_ms": 5000, "end_ms": 7000, "text": "Beyond 2s segment."},
            ],
            "questions": [
                {
                    "id": "q1",
                    "ordinal": 0,
                    "prompt": "Q1?",
                    "choices": ["A", "B"],
                    "correct": 0,
                    "evidence": [
                        {"start_ms": 0, "end_ms": 1000, "quote": "Opening segment."},
                        {"start_ms": 99000, "end_ms": 101000, "quote": "Out of range."},
                    ],
                }
            ],
        }
    )

    # 1) Save a strict writing draft on the shared DB.
    window.open_material("writing", "writing-failure-learning", mode="strict")
    qtbot.wait(40)
    wp = window.pages["practice"].panels["writing"]
    wp.editor.setPlainText("Combined strict writing draft.")
    wp._save()
    writing_aid = wp.session.attempt_id

    # 2) Open strict listening on the 2s WAV, answer, then atomically restart unfinished listening.
    window.open_material("listening", "comb-listen-2s", mode="strict")
    listening = window.pages["practice"].panels["listening"]
    qtbot.waitUntil(lambda: listening.player is not None and listening.player.duration() > 0, timeout=4000)
    listening.blocks[0].group.button(1).click()
    old_listen_aid = listening.session.attempt_id

    def accept_restart(box_self):
        for btn in box_self.buttons():
            if btn.text() == "重做本题":
                btn.click()
                return 0
        raise AssertionError("confirm button not found")

    monkeypatch.setattr(QMessageBox, "exec", accept_restart)
    listening.restart_button.click()
    qtbot.wait(60)
    assert listening.session.attempt_id != old_listen_aid
    assert listening.mode == "strict"
    assert listening.session.answers == {}
    assert listening.session.position_ms == 0
    assert not listening.player.isPlaying()

    # 3) Submit restarted listening -> review hides seek:99000 / seek:5000 while keeping seek:0.
    listening.blocks[0].group.button(0).click()
    listening._submit()
    qtbot.wait(40)
    html_text = listening.review.toHtml()
    assert "seek:0" in html_text
    assert "seek:99000" not in html_text
    assert "seek:5000" not in html_text
    listening._anchor(QUrl("seek:99000"))
    assert "超出音频时长" in listening.status.text()

    # 4) Writing strict draft remained untouched; cross-material attempt_id from listening is rejected by writing.
    wp.open("writing-failure-learning", attempt_id=listening.session.attempt_id, review=True)
    assert wp.stack.currentWidget() is wp.list_page
    assert "不匹配" in wp.status.text()

    wp.open("writing-failure-learning", attempt_id=writing_aid, mode="strict")
    qtbot.wait(40)
    assert wp.mode == "strict"
    assert wp.editor.toPlainText() == "Combined strict writing draft."
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    wp._submit()
    assert window.db.get_attempt(writing_aid)["score"] is None
    assert wp.mode_badge.text() == "已提交 · 未自评"
    window.close()


def test_vocabulary_fsrs_recall_shortcuts_duplicate_guard_cet_isolation_and_fallback_notice(qtbot, tmp_path):
    window = MainWindow(tmp_path / "vocab-fsrs-data")
    qtbot.addWidget(window)
    window.show()
    window.open_practice("vocabulary")
    vocab = window.pages["practice"].panels["vocabulary"]

    # Recall-first: rating buttons disabled before reveal, calling save() before reveal is ignored.
    before_reviews = window.db.log_count()
    assert not vocab.buttons["good"].isEnabled()
    vocab.save("good")
    assert window.db.log_count() == before_reviews

    # Reveal and trigger duplicate rapid keypress/save on same card -> only 1 review written.
    vocab.show_answer()
    assert vocab.buttons["good"].isEnabled()
    vocab.save("good")
    vocab.save("good")
    assert window.db.log_count() == before_reviews + 1

    # Invalid legacy review triggers non-silent fallback feedback on UI.
    next_card = vocab.state["card"]
    assert next_card is not None
    window.db.conn.execute(
        "INSERT INTO reviews(card_id,reviewed,rating,due,mode,elapsed_ms) VALUES(?,1700000000,'bad_old',1700001000,'vocab',0)",
        (next_card["id"],),
    )
    window.db.conn.commit()
    vocab.show_answer()
    vocab.save("good")
    assert vocab.feedback.isVisible()
    assert "旧复习记录不完整或无效" in vocab.feedback.text()

    # Early mistake review preserves future long-term due and displays notice.
    long_card_id = next_card["id"]
    future_due = int(window.db.card(long_card_id)["due"]) + 86400 * 10
    window.db.conn.execute("UPDATE cards SET due=?, active_miss=1 WHERE id=?", (future_due, long_card_id))
    window.db.conn.commit()
    vocab.misses.setChecked(True)
    qtbot.wait(30)
    assert vocab.state["card"] is not None and vocab.state["card"]["id"] == long_card_id
    before_early_reviews = window.db.vocabulary_stats("CET6")["reviews"]
    vocab.show_answer()
    vocab.save("again")
    assert window.db.card(long_card_id)["due"] == future_due
    assert "未改动该词原有长期到期时间" in vocab.feedback.text()
    assert window.db.vocabulary_stats("CET6")["reviews"] == before_early_reviews + 1
    latest_row = window.db.conn.execute(
        "SELECT mode FROM reviews WHERE card_id=? ORDER BY id DESC LIMIT 1", (long_card_id,)
    ).fetchone()
    assert latest_row["mode"] == "vocab_early"
    from PySide6.QtWidgets import QLabel
    window.pages["review"].refresh()
    assert f"已复习 {before_early_reviews + 1} 次" in " ".join(
        w.text() for w in window.pages["review"].vocab_tab.findChildren(QLabel)
    )

    # CET4 / CET6 isolation: switching level loads CET4 deck without touching CET6 cards.
    vocab.misses.setChecked(False)
    window.level = "CET4"
    vocab.refresh()
    qtbot.wait(30)
    assert "CET4" in vocab.progress.text()
    window.close()


@pytest.mark.parametrize(("kind", "materials"), [
    ("listening", ("listening-urban-trees", "listening-part-time-job")),
    ("reading", ("reading-quiet-boredom", "reading4-walking-thinking")),
])
def test_review_page_wrong_answer_reopens_matching_material_and_attempt(qtbot, tmp_path, kind, materials):
    from PySide6.QtWidgets import QFrame, QLabel, QPushButton

    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    practice = window.pages["practice"]
    panel = practice.panels[kind]
    attempts = {}
    for mid in materials:
        window.open_material(kind, mid, mode="assisted")
        attempts[mid] = (panel.material["title"], panel.session.attempt_id)
        for idx, question in enumerate(panel.material["questions"]):
            correct = int(question["correct"])
            choice = (correct + 1) % len(question["choices"]) if idx == 0 else correct
            if kind == "listening":
                panel.blocks[idx].group.button(choice).click()
            else:
                panel.session.select(idx, choice)
        if kind == "reading":
            panel.session.save()
        panel._submit()
    assert {row["attempt_id"] for row in window.db.wrong_answers(kind)} == {
        aid for _, aid in attempts.values()
    }

    for mid, (title, aid) in attempts.items():
        window.go("review")
        review = window.pages["review"]
        tab = getattr(review, f"{kind}_tab")
        review.tabs.setCurrentIndex(1 if kind == "listening" else 2)
        qtbot.wait(30)
        cards = [
            card for card in tab.findChildren(QFrame)
            if card.objectName() == "card"
            and any(label.text() == title for label in card.findChildren(QLabel))
        ]
        assert len(cards) == 1
        action = next(button for button in cards[0].findChildren(QPushButton) if button.text() == "回看这道题")
        action.click()
        assert window.stack.currentWidget() is practice
        assert practice.tabs.currentWidget() is panel
        assert panel.review_mode
        assert panel.material["id"] == mid
        assert panel.result["id"] == aid
    window.close()
    if kind == "listening":
        assert panel.player.source().isEmpty()
        qtbot.wait(50)


def test_listening_switch_material_clears_stale_now_label(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    panel = window.pages["practice"].panels["listening"]
    stale = "trees lower street temperatures"

    window.open_material("listening", "listening-urban-trees", mode="assisted")
    qtbot.waitUntil(panel._can_seek_media, timeout=5000)
    panel._seek(15000)
    qtbot.waitUntil(lambda: stale in panel.now_label.text(), timeout=2000)

    window.open_material("listening", "listening-part-time-job", mode="assisted")
    assert stale not in panel.now_label.text()
    qtbot.wait(100)
    assert stale not in panel.now_label.text()
    assert "交卷后显示原文" in panel.review.toHtml()
    assert not panel.review_mode
    window.close()


def test_listening_position_changed_ignores_when_material_is_none(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    panel = window.pages["practice"].panels["listening"]
    window.open_material("listening", "listening-urban-trees", mode="assisted")
    qtbot.waitUntil(panel._can_seek_media, timeout=5000)
    window.close()
    assert panel.material is None
    panel._position_changed(15000)


def test_reading_scroll_restore_does_not_run_after_window_is_destroyed(qtbot, tmp_path):
    from PySide6.QtCore import QCoreApplication, QEvent

    window = MainWindow(tmp_path)
    window.show()
    window.open_material("reading", "reading-quiet-boredom", mode="strict")
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qtbot.wait(100)


def test_reading_close_quiesces_autosave_and_persists_draft(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.resize(1180, 820)
    window.show()
    panel = window.pages["practice"].panels["reading"]
    panel.passage.setFixedHeight(80)
    material_id = "reading-quiet-boredom"
    window.open_material("reading", material_id, mode="strict")
    bar = panel.passage.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() >= 87 and not panel._scroll_restore_timer.isActive())
    panel.session.select(0, 1)
    panel.current_index = 1
    bar.setValue(87)
    panel._save_timer.start(20)
    try:
        # Intentionally keep the closed QWidget alive through another timer cycle.
        assert window.close()
        assert not panel._save_timer.isActive()
        assert not panel._scroll_restore_timer.isActive()
        qtbot.wait(60)
    finally:
        panel._save_timer.stop()
        panel._scroll_restore_timer.stop()

    resumed = MainWindow(tmp_path)
    qtbot.addWidget(resumed)
    resumed.resize(1180, 820)
    resumed.show()
    resumed_panel = resumed.pages["practice"].panels["reading"]
    resumed_panel.passage.setFixedHeight(80)
    try:
        resumed.open_material("reading", material_id, mode="strict")
        qtbot.waitUntil(lambda: resumed_panel.passage.verticalScrollBar().value() == 87)
        assert resumed_panel.session.answers == {0: 1}
        assert resumed_panel.current_index == 1
    finally:
        resumed.close()


def test_reading_rapid_switch_restores_only_current_passage(qtbot, tmp_path):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.resize(1180, 820)
    window.show()
    panel = window.pages["practice"].panels["reading"]
    panel.passage.setFixedHeight(80)
    first = "reading-quiet-boredom"
    second = "reading4-walking-thinking"
    window.db.save_reading_progress(first, 0, 550, 54, 0)
    window.db.save_reading_progress(second, 0, 550, 87, 0)

    window.open_material("reading", first, mode="strict")
    window.open_material("reading", second, mode="strict")
    bar = panel.passage.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.value() == 87)
    assert panel.material["id"] == second

    window.open_material("reading", first, mode="strict")
    panel.reset_session()
    bar.setValue(0)
    qtbot.wait(100)
    assert bar.value() == 0
    window.close()


@pytest.mark.parametrize(("kind", "material_id"), [
    ("reading", "reading-quiet-boredom"),
    ("listening", "listening-part-time-job"),
])
def test_long_exercise_title_keeps_full_name_available(qtbot, qapp, tmp_path, kind, material_id):
    prior_font, prior_palette, prior_style = qapp.font(), qapp.palette(), qapp.styleSheet()
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    panel = window.pages["practice"].panels[kind]
    try:
        apply_theme(qapp)
        window.resize(900, 620)
        window.show()
        window.open_material(kind, material_id, mode="strict")
        title = panel.title
        full_title = "CET listening and careful reading · 双语强化练习 " * 6
        title.setText(full_title)
        qtbot.waitUntil(lambda: title.text().endswith("…"))
        assert window.width() == 900
        assert 0 < title.contentsRect().width() < title.fontMetrics().horizontalAdvance(full_title)
        assert title.toolTip() == full_title
        assert title.accessibleName() == full_title
        assert panel.back.isVisible() and panel.back.isEnabled()

        assert title.font().pixelSize() == 17
        starting_height = title.fontMetrics().height()
        starting_advance = title.fontMetrics().horizontalAdvance(full_title)
        window.set_font_scale(1.35)
        qtbot.waitUntil(lambda: title.font().pixelSize() == 22)
        assert title.fontMetrics().height() > starting_height
        assert title.fontMetrics().horizontalAdvance(full_title) > starting_advance
        assert title.accessibleName() == full_title
        assert panel.back.isVisible() and panel.back.isEnabled()
    finally:
        panel.reset_session()
        window.close()
        qapp.setStyleSheet(prior_style)
        qapp.setPalette(prior_palette)
        qapp.setFont(prior_font)


def test_elided_label_uses_actual_width_and_resolves_font_change(qtbot):
    title = ElidedLabel("testTitle")
    qtbot.addWidget(title)
    label_text = "CET-6 城市微气候调节与生态环境改善实践"
    font = title.font()
    font.setPixelSize(16)
    title.setFont(font)
    title.setText(label_text)
    adequate_width = title.fontMetrics().horizontalAdvance(label_text) + 24
    title.resize(adequate_width, 80)
    title.show()
    qtbot.waitUntil(lambda: title.text() == label_text)
    assert not title.toolTip()

    title.resize(adequate_width // 2, 80)
    qtbot.waitUntil(lambda: title.text().endswith("…"))
    assert title.toolTip() == label_text
    assert title.accessibleName() == label_text
    title.resize(adequate_width, 80)
    qtbot.waitUntil(lambda: title.text() == label_text)
    assert not title.toolTip()

    starting_height = title.fontMetrics().height()
    starting_advance = title.fontMetrics().horizontalAdvance(label_text)
    font.setPixelSize(40)
    title.setFont(font)
    assert title.font().pixelSize() == 40
    assert title.fontMetrics().height() > starting_height
    assert title.fontMetrics().horizontalAdvance(label_text) > starting_advance
    qtbot.waitUntil(lambda: title.text().endswith("…"))
    assert title.toolTip() == label_text
    assert title.accessibleName() == label_text


@pytest.mark.parametrize(("kind", "first", "second"), [
    ("reading", "reading-quiet-boredom", "reading4-walking-thinking"),
    ("listening", "listening-part-time-job", "listening-urban-trees"),
])
def test_leaving_exercise_clears_hidden_title_until_next_material(qtbot, tmp_path, kind, first, second):
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.resize(900, 620)
    window.show()
    panel = window.pages["practice"].panels[kind]
    try:
        window.open_material(kind, first, mode="strict")
        assert panel.stack.currentWidget() is panel.session_page
        previous = panel.material["title"]
        assert panel.title.accessibleName() == previous
        long_title = previous + " · Long exercise title " * 25
        panel.title.setText(long_title)
        qtbot.waitUntil(lambda: panel.title.toolTip() == long_title)

        panel.back.click()
        assert panel.stack.currentWidget() is panel.list_page
        assert panel.title.text() == ""
        assert panel.title.toolTip() == ""
        assert panel.title.accessibleName() == ""

        window.open_material(kind, second, mode="strict")
        assert panel.stack.currentWidget() is panel.session_page
        assert panel.material["title"] != previous
        assert panel.title.accessibleName() == panel.material["title"]
        assert panel.title.toolTip() != long_title
    finally:
        window.close()


def test_reading_nav_counter_stays_single_line(qtbot, qapp, tmp_path):
    prior_font, prior_palette, prior_style = qapp.font(), qapp.palette(), qapp.styleSheet()
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    panel = window.pages["practice"].panels["reading"]

    def check_counter(expected):
        qtbot.wait(30)
        counter = panel.counter
        assert counter.text() == expected
        assert counter.contentsRect().width() >= counter.fontMetrics().horizontalAdvance(expected)
        assert counter.height() < 2 * counter.fontMetrics().height()
        controls = (panel.prev, panel.next, counter, panel.submit_button)
        for widget in controls:
            assert widget.isVisible()
            assert widget.parentWidget().rect().contains(widget.geometry())
        for left, right in zip(controls, controls[1:]):
            assert left.geometry().right() < right.geometry().left()

    try:
        apply_theme(qapp)
        window.resize(1080, 820)
        window.show()
        window.open_material("reading", "reading-quiet-boredom", mode="strict")
        qtbot.waitUntil(lambda: panel.passage.isVisible() and panel.qscroll.isVisible())
        check_counter("1 / 5")

        base_height = panel.counter.fontMetrics().height()
        window.resize(1280, 840)
        window.set_font_scale(1.35)
        qtbot.waitUntil(lambda: panel.counter.fontMetrics().height() > base_height)
        assert panel.passage.isVisible() and panel.qscroll.isVisible()
        check_counter("1 / 5")
        panel.next.click()
        check_counter("2 / 5")

        window.set_font_scale(1.0)
        window.resize(900, 620)
        qtbot.waitUntil(lambda: panel.pane_toggle.isVisible() and not panel.passage.isVisible())
        assert not panel.single_toggle.isEnabled()
        assert panel.qscroll.isVisible()
        check_counter("2 / 5")
    finally:
        window.close()
        qapp.setStyleSheet(prior_style)
        qapp.setPalette(prior_palette)
        qapp.setFont(prior_font)


def test_reading_keyboard_selection_keeps_radio_focus(qtbot, qapp, tmp_path):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QLabel

    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    panel = window.pages["practice"].panels["reading"]

    def answered_badge_visible():
        return any(w.text() == "已作答" and w.isVisible() for w in panel.qbody.findChildren(QLabel))

    def key(widget, key):
        qtbot.keyClick(widget, key)
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()

    try:
        window.resize(1180, 820)
        window.show()
        window.activateWindow()
        qtbot.waitUntil(window.isActiveWindow)
        window.open_material("reading", "reading-quiet-boredom", mode="strict")
        radio_a, radio_b = panel._buttons[:2]
        radio_a.setFocus()
        assert qapp.focusWidget() is radio_a
        assert not answered_badge_visible()

        key(radio_a, Qt.Key.Key_Space)
        assert panel.session.answers[0] == 0
        assert qapp.focusWidget() is panel._buttons[0]
        assert qapp.focusWidget() is radio_a
        assert answered_badge_visible()

        key(radio_a, Qt.Key.Key_Down)
        assert qapp.focusWidget() is radio_b
        assert radio_b.isChecked() and panel.session.answers[0] == 1
        key(radio_b, Qt.Key.Key_Up)
        assert qapp.focusWidget() is radio_a
        assert radio_a.isChecked() and panel.session.answers[0] == 0

        panel.next.setFocus()
        key(panel.next, Qt.Key.Key_Space)
        assert panel.counter.text() == "2 / 5"
        assert not answered_badge_visible()
        panel.prev.setFocus()
        key(panel.prev, Qt.Key.Key_Space)
        assert panel.counter.text() == "1 / 5"
        assert panel._buttons[0].isChecked() and answered_badge_visible()
    finally:
        window.close()


@pytest.mark.parametrize("size", [(1180, 820), (900, 620)])
def test_listening_back_restores_same_material_focus(qtbot, qapp, tmp_path, size):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QPushButton

    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    panel = window.pages["practice"].panels["listening"]

    def pump():
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()

    def press(widget):
        qtbot.keyClick(widget, Qt.Key.Key_Space)
        pump()

    try:
        with window.db.conn:
            window.db.conn.execute("UPDATE materials SET level='CET6' WHERE id='listening-part-time-job'")
        window.resize(*size)
        window.show()
        window.activateWindow()
        qtbot.waitUntil(window.isActiveWindow)
        window.open_practice("listening")
        pump()
        rows = window.db.list_materials("listening", "CET6")
        assert len(rows) == 2
        second = rows[1]["id"]

        def actions():
            return [b for b in panel.list_body.findChildren(QPushButton) if b.text() in ("开始", "继续")]

        actions()[1].setFocus()
        press(qapp.focusWidget())
        assert panel.material["id"] == second
        radio = panel.blocks[0].group.button(1)
        radio.setFocus()
        press(radio)
        assert panel.session.answers[0] == 1

        panel.back.setFocus()
        press(panel.back)
        assert panel.stack.currentWidget() is panel.list_page
        assert qapp.focusWidget() is actions()[1]
        assert qapp.focusWidget().text() == "继续"
        panel.refresh()
        pump()
        assert qapp.focusWidget() is actions()[1]
        press(qapp.focusWidget())
        assert panel.material["id"] == second
        assert panel.session.answers[0] == 1

        qtbot.mouseClick(panel.back, Qt.MouseButton.LeftButton)
        pump()
        assert qapp.focusWidget() is actions()[1]
        with window.db.conn:
            window.db.conn.execute("UPDATE materials SET level='CET4' WHERE kind='listening'")
        panel.refresh()
        pump()
        assert not actions()
        assert qapp.focusWidget().text() == "导入听力包"
    finally:
        window.close()


def test_listening_slider_keyboard_seek_updates_player_and_draft_once(qtbot, tmp_path, monkeypatch):
    mid = "listening-urban-trees"
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    panel = window.pages["practice"].panels["listening"]
    try:
        window.open_material("listening", mid, mode="assisted")
        qtbot.waitUntil(panel._can_seek_media, timeout=5000)
        assert panel.session is not None
        from unittest.mock import Mock
        mark = Mock(wraps=panel.session.mark_event)
        monkeypatch.setattr(panel.session, "mark_event", mark)
        slider = panel.slider
        slider.setValue(12000)
        assert panel.player.position() == 0
        slider.setValue(0)

        end = slider.maximum()
        for key, ms in ((Qt.Key.Key_Right, 5000), (Qt.Key.Key_PageUp, 20000),
                        (Qt.Key.Key_Left, 15000), (Qt.Key.Key_PageDown, 0),
                        (Qt.Key.Key_End, end), (Qt.Key.Key_Home, 0)):
            mark.reset_mock()
            qtbot.keyClick(slider, key)
            qtbot.waitUntil(lambda: panel.player.position() == ms)
            assert panel.session.position_ms == slider.value() == ms
            assert [call.args[1]["ms"] for call in mark.call_args_list if call.args[0] == "seek"] == [ms]

        mark.reset_mock()
        slider.setSliderDown(True)
        slider.setSliderPosition(25000)
        slider.setSliderDown(False)
        qtbot.waitUntil(lambda: panel.player.position() == 25000)
        assert [call.args[1]["ms"] for call in mark.call_args_list if call.args[0] == "seek"] == [25000]

        qtbot.keyClick(slider, Qt.Key.Key_PageUp)
        assert panel.session.position_ms == 40000
        panel.back.click()
        window.open_material("listening", mid, mode="assisted")
        qtbot.waitUntil(lambda: panel.player.position() == 40000)
        assert panel.session.position_ms == panel.slider.value() == 40000
    finally:
        window.close()


def test_listening_slider_keyboard_cannot_seek_during_strict_practice(qtbot, tmp_path):
    from PySide6.QtWidgets import QAbstractSlider

    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    panel = window.pages["practice"].panels["listening"]
    try:
        window.open_material("listening", "listening-urban-trees", mode="strict")
        qtbot.waitUntil(panel._can_seek_media, timeout=5000)
        assert not panel.slider.isEnabled()
        qtbot.keyClick(panel.slider, Qt.Key.Key_End)
        panel.slider.triggerAction(QAbstractSlider.SliderAction.SliderPageStepAdd)
        assert panel.player.position() == panel.session.position_ms == panel.slider.value() == 0
    finally:
        window.close()


def test_today_repeated_refresh_clears_child_layouts_and_keeps_latest_entries(qtbot, qapp, tmp_path):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QLabel, QPushButton
    from cet_sprint.ui.today import PlanRow

    window = MainWindow(tmp_path)
    qtbot.addWidget(window)

    def pump():
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()

    try:
        window.show()
        window.open_material("listening", "listening-urban-trees", mode="assisted")
        listening = window.pages["practice"].panels["listening"]
        qtbot.waitUntil(listening._can_seek_media, timeout=5000)
        listening.blocks[0].group.button(0).click()
        listening._save()
        draft_aid = listening.session.attempt_id
        today = window.pages["today"]
        for width, height in ((1180, 820), (900, 620)):
            window.resize(width, height)
            window.go("today")
            for minutes in (60, 15, 45, 15):
                window.set_daily_minutes(minutes)
                window.go("practice")
                window.go("today")
                pump()
            assert window.width() == width and window.height() == height
            continue_labels = today.continue_card.findChildren(QLabel)
            continue_titles = [lb for lb in continue_labels if lb.text() == "继续上次"]
            assert len(continue_titles) == 1 and continue_titles[0].isVisible()
            continue_buttons = [
                btn for btn in today.continue_card.findChildren(QPushButton) if btn.text() == "继续这次练习"
            ]
            assert len(continue_buttons) == 1 and continue_buttons[0].isVisible()
            plan_labels = [lb for lb in today.plan_card.findChildren(QLabel) if lb.parent() is today.plan_card]
            plan_titles = [lb for lb in plan_labels if lb.text() == "今天必做"]
            assert len(plan_titles) == 1 and plan_titles[0].isVisible()
            budget_labels = [lb for lb in plan_labels if lb.text().startswith("按 ") and lb.text().endswith("分钟预算生成")]
            assert [lb.text() for lb in budget_labels] == ["按 15 分钟预算生成"]
            assert budget_labels[0].isVisible()
            continue_buttons[0].click()
            pump()
            assert listening.material["id"] == "listening-urban-trees"
            assert listening.session.attempt_id == draft_aid
            window.go("today")
            pump()
            listening_rows = [
                row for row in today.plan_card.findChildren(PlanRow) if row.item.get("kind") == "listening"
            ]
            assert len(listening_rows) == 1
            row_buttons = listening_rows[0].findChildren(QPushButton)
            assert len(row_buttons) == 1
            row_buttons[0].click()
            pump()
            assert listening.material["id"] == "listening-urban-trees"
            assert listening.session.attempt_id == draft_aid
    finally:
        window.close()
        pump()


def test_listening_list_continue_binds_each_row_draft_mode(qtbot, tmp_path, monkeypatch):
    import sys

    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    try:
        # Put both bundled listening demo materials into CET6 so the list has two rows.
        window.db.conn.execute("UPDATE materials SET level='CET6' WHERE kind='listening'")
        window.db.conn.commit()
        materials = window.db.list_materials("listening", "CET6")
        assert len(materials) == 2
        first, second = materials[0], materials[1]

        # Row 1 has a strict draft; Row 2 has no draft.
        strict_aid = window.db.create_attempt(
            first["id"], "listening", "strict", "CET6", 4, assistance={"mode": "strict"}
        )
        window.db.save_draft(
            strict_aid,
            {"answers": {"0": 1}, "position_ms": 4200, "text": "", "current_index": 0},
            assistance={"mode": "strict"},
            material_id=first["id"],
        )

        slot_errors: list[BaseException] = []
        monkeypatch.setattr(sys, "excepthook", lambda exc_type, exc, tb: slot_errors.append(exc))

        window.open_practice("listening")
        panel = window.pages["practice"].panels["listening"]
        panel.refresh()
        qtbot.wait(40)

        assert panel._list_actions[first["id"]].text() == "继续"
        assert panel._list_actions[second["id"]].text() == "开始"
        qtbot.mouseClick(panel._list_actions[first["id"]], Qt.MouseButton.LeftButton)
        qtbot.wait(60)

        assert not slot_errors, f"Unexpected Qt slot exception: {slot_errors!r}"
        assert panel.session is not None
        assert panel.material["id"] == first["id"]
        assert panel.session.attempt_id == strict_aid
        assert panel.mode == "strict" and panel.session.mode == "strict"
        assert panel.mode_badge.text() == "严格模式"
        assert panel.session.answers == {0: 1}
        assert panel.session.position_ms == 4200

        # Now give Row 2 an assisted draft and verify Row 1 still passes its own id/mode.
        panel._close()
        qtbot.wait(40)
        assisted_aid = window.db.create_attempt(
            second["id"], "listening", "assisted", "CET6", 4, assistance={"mode": "assisted"}
        )
        window.db.save_draft(
            assisted_aid,
            {"answers": {"0": 2}, "position_ms": 9100, "text": "", "current_index": 0},
            assistance={"mode": "assisted"},
            material_id=second["id"],
        )
        panel.refresh()
        qtbot.wait(40)
        assert panel._list_actions[first["id"]].text() == "继续"
        assert panel._list_actions[second["id"]].text() == "继续"

        opened: list[tuple[str, str | None, str]] = []
        real_open = panel.open

        def spy_open(material_id, attempt_id=None, review=False, mode="assisted"):
            opened.append((material_id, attempt_id, mode))
            return real_open(material_id, attempt_id=attempt_id, review=review, mode=mode)

        monkeypatch.setattr(panel, "open", spy_open)

        qtbot.mouseClick(panel._list_actions[first["id"]], Qt.MouseButton.LeftButton)
        qtbot.wait(60)
        assert not slot_errors, f"Unexpected Qt slot exception: {slot_errors!r}"
        assert opened == [(first["id"], strict_aid, "strict")]
        assert panel.session.attempt_id == strict_aid
        assert panel.mode == "strict"
        assert panel.session.answers == {0: 1}
        assert panel.session.position_ms == 4200

        panel._close()
        qtbot.wait(40)
        qtbot.mouseClick(panel._list_actions[second["id"]], Qt.MouseButton.LeftButton)
        qtbot.wait(60)
        assert opened[-1] == (second["id"], assisted_aid, "assisted")
        assert panel.session.attempt_id == assisted_aid
        assert panel.mode == "assisted"
        assert panel.session.answers == {0: 2}
        assert panel.session.position_ms == 9100
    finally:
        window.close()
        qtbot.wait(20)


def test_today_plan_rows_show_continue_draft_and_preserve_strict_attempts(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QLabel, QPushButton

    from cet_sprint.ui.today import PlanRow

    for width, height in ((900, 620), (1180, 820)):
        case_dir = tmp_path / f"w{width}x{height}"
        case_dir.mkdir()
        window = MainWindow(case_dir)
        qtbot.addWidget(window)
        window.resize(width, height)
        window.show()
        qtbot.wait(80)
        try:
            window.set_daily_minutes(15)
            today = window.pages["today"]
            lp = window.pages["practice"].panels["listening"]
            wp = window.pages["practice"].panels["writing"]
            l_mid = window.db.list_materials("listening", "CET6")[0]["id"]
            w_mid = window.db.list_materials("writing", "CET6")[0]["id"]

            def plan_row_for(kind: str) -> PlanRow:
                rows = [
                    r for r in today.plan_card.findChildren(PlanRow)
                    if r.isVisible() and r.item.get("kind") == kind
                ]
                assert len(rows) == 1
                return rows[0]

            def row_texts(row: PlanRow) -> tuple[list[str], list[str]]:
                labels = [lb.text() for lb in row.findChildren(QLabel) if lb.isVisible()]
                buttons = [b.text() for b in row.findChildren(QPushButton) if b.isVisible()]
                return labels, buttons

            # 1) Fresh state (no drafts, not done): both rows show "开始".
            window.go("today")
            qtbot.wait(40)
            l_labels, l_btns = row_texts(plan_row_for("listening"))
            w_labels, w_btns = row_texts(plan_row_for("writing"))
            assert l_btns == ["开始"] and "已完成" not in l_labels and "有草稿" not in l_labels
            assert w_btns == ["开始"] and "已完成" not in w_labels and "有草稿" not in w_labels

            # 2) Coexisting listening(strict) + writing(strict) drafts: both show "有草稿" + "继续草稿"
            #    and explicitly pass their own attempt_id and strict mode.
            l_draft1 = window.db.create_attempt(
                l_mid, "listening", "strict", "CET6", 4, assistance={"mode": "strict"}
            )
            window.db.save_draft(
                l_draft1,
                {"answers": {"0": 1}, "position_ms": 3600, "text": "", "current_index": 0},
                assistance={"mode": "strict"},
                material_id=l_mid,
            )
            w_draft1 = window.db.create_attempt(
                w_mid, "writing", "strict", "CET6", 0, assistance={"mode": "strict"}
            )
            window.db.save_draft(
                w_draft1,
                {"answers": {}, "position_ms": 0, "text": "Strict draft one.", "current_index": 0},
                assistance={"mode": "strict"},
                material_id=w_mid,
            )

            window.go("today")
            qtbot.wait(40)
            l_row = plan_row_for("listening")
            w_row = plan_row_for("writing")
            l_labels, l_btns = row_texts(l_row)
            w_labels, w_btns = row_texts(w_row)
            assert "有草稿" in l_labels and "已完成" not in l_labels and l_btns == ["继续草稿"]
            assert "有草稿" in w_labels and "已完成" not in w_labels and w_btns == ["继续草稿"]
            assert l_row.width() <= today.scroll.viewport().width()
            assert w_row.width() <= today.scroll.viewport().width()

            opened_calls: list[tuple[str, str, str | None, str]] = []
            real_open_material = window.open_material

            def spy_open_material(kind, material_id, attempt_id=None, review=False, mode="assisted"):
                opened_calls.append((kind, material_id, attempt_id, mode))
                return real_open_material(kind, material_id, attempt_id=attempt_id, review=review, mode=mode)

            monkeypatch.setattr(window, "open_material", spy_open_material)

            qtbot.mouseClick(l_row.findChildren(QPushButton)[0], Qt.MouseButton.LeftButton)
            qtbot.wait(50)
            assert opened_calls[-1] == ("listening", l_mid, l_draft1, "strict")
            assert lp.session.attempt_id == l_draft1 and lp.mode == "strict"
            assert lp.session.answers == {0: 1} and lp.session.position_ms == 3600

            window.go("today")
            qtbot.wait(40)
            qtbot.mouseClick(plan_row_for("writing").findChildren(QPushButton)[0], Qt.MouseButton.LeftButton)
            qtbot.wait(50)
            assert opened_calls[-1] == ("writing", w_mid, w_draft1, "strict")
            assert wp.session.attempt_id == w_draft1 and wp.mode == "strict"
            assert wp.editor.toPlainText() == "Strict draft one."

            # 3) Complete both today, with NO remaining draft -> "已完成" + "再做一次", metric 2/2.
            lp.session.submit()
            lp._close()
            wp.session.submit_text()
            wp._close()
            qtbot.wait(40)

            window.go("today")
            qtbot.wait(40)
            assert today.metric_plan.value.text() == "2/2"
            l_labels, l_btns = row_texts(plan_row_for("listening"))
            w_labels, w_btns = row_texts(plan_row_for("writing"))
            assert "已完成" in l_labels and "有草稿" not in l_labels and l_btns == ["再做一次"]
            assert "已完成" in w_labels and "有草稿" not in w_labels and w_btns == ["再做一次"]

            # 4) Same day completed + NEW strict drafts -> keep "已完成" & 2/2, add "有草稿" + "继续草稿",
            #    click opens new strict draft without overwriting completed records.
            l_draft2 = window.db.create_attempt(
                l_mid, "listening", "strict", "CET6", 4, assistance={"mode": "strict"}
            )
            window.db.save_draft(
                l_draft2,
                {"answers": {"0": 2}, "position_ms": 5100, "text": "", "current_index": 0},
                assistance={"mode": "strict"},
                material_id=l_mid,
            )
            w_draft2 = window.db.create_attempt(
                w_mid, "writing", "strict", "CET6", 0, assistance={"mode": "strict"}
            )
            window.db.save_draft(
                w_draft2,
                {"answers": {}, "position_ms": 0, "text": "Second strict draft today.", "current_index": 0},
                assistance={"mode": "strict"},
                material_id=w_mid,
            )

            window.go("today")
            qtbot.wait(40)
            assert today.metric_plan.value.text() == "2/2"
            l_row2 = plan_row_for("listening")
            w_row2 = plan_row_for("writing")
            l_labels2, l_btns2 = row_texts(l_row2)
            w_labels2, w_btns2 = row_texts(w_row2)
            assert "已完成" in l_labels2 and "有草稿" in l_labels2 and l_btns2 == ["继续草稿"]
            assert "已完成" in w_labels2 and "有草稿" in w_labels2 and w_btns2 == ["继续草稿"]
            assert l_row2.width() <= today.scroll.viewport().width()
            assert w_row2.width() <= today.scroll.viewport().width()

            qtbot.mouseClick(l_row2.findChildren(QPushButton)[0], Qt.MouseButton.LeftButton)
            qtbot.wait(50)
            assert opened_calls[-1] == ("listening", l_mid, l_draft2, "strict")
            assert lp.session.attempt_id == l_draft2 and lp.mode == "strict"
            assert lp.session.answers == {0: 2} and lp.session.position_ms == 5100
            assert window.db.latest_completed_attempt(l_mid)["id"] == l_draft1

            window.go("today")
            qtbot.wait(40)
            qtbot.mouseClick(plan_row_for("writing").findChildren(QPushButton)[0], Qt.MouseButton.LeftButton)
            qtbot.wait(50)
            assert opened_calls[-1] == ("writing", w_mid, w_draft2, "strict")
            assert wp.session.attempt_id == w_draft2 and wp.mode == "strict"
            assert wp.editor.toPlainText() == "Second strict draft today."
            assert window.db.latest_completed_attempt(w_mid)["id"] == w_draft1
        finally:
            window.close()
            qtbot.wait(20)


def test_today_plan_row_fits_narrow_viewport_with_large_font(qtbot, tmp_path):
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton

    from cet_sprint.ui.today import PlanRow

    app = QApplication.instance()
    apply_theme(app, 1.25)
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    try:
        window.set_font_scale(1.25)
        window.set_daily_minutes(15)
        l_mid = window.db.list_materials("listening", "CET6")[0]["id"]
        long_title = (
            "Why Modern Metropolitan Cities Need More Urban Trees and Green Corridors for Climate Resilience"
        )
        window.db.conn.execute("UPDATE materials SET title=? WHERE id=?", (long_title, l_mid))
        window.db.conn.commit()

        # Same day completed + new strict draft -> shows minutes + "已完成" + "有草稿" + "继续草稿".
        completed_aid = window.db.create_attempt(
            l_mid, "listening", "strict", "CET6", 4, assistance={"mode": "strict"}
        )
        window.db.submit_attempt(completed_aid, [], score=3, total=4, duration_ms=1000)
        draft_aid = window.db.create_attempt(
            l_mid, "listening", "strict", "CET6", 4, assistance={"mode": "strict"}
        )
        window.db.save_draft(
            draft_aid,
            {"answers": {"0": 2}, "position_ms": 5100, "text": "", "current_index": 0},
            assistance={"mode": "strict"},
            material_id=l_mid,
        )

        today = window.pages["today"]
        today.scroll.setFixedWidth(668)
        window.resize(900, 620)
        window.show()
        window.go("today")
        qtbot.wait(60)

        vp_w = today.scroll.viewport().width()
        assert 650 <= vp_w <= 670
        rows = [
            r for r in today.plan_card.findChildren(PlanRow)
            if r.isVisible() and r.item.get("kind") == "listening"
        ]
        assert len(rows) == 1
        row = rows[0]
        assert row.width() <= vp_w, f"PlanRow {row.width()}px > viewport {vp_w}px"
        assert row.minimumSizeHint().width() <= vp_w
        assert today.scroll.horizontalScrollBar().maximum() == 0

        labels = [lb.text() for lb in row.findChildren(QLabel) if lb.isVisible()]
        buttons = [b for b in row.findChildren(QPushButton) if b.isVisible()]
        assert "已完成" in labels and "有草稿" in labels
        assert [b.text() for b in buttons] == ["继续草稿"]

        title_widgets = row.findChildren(ElidedLabel)
        assert len(title_widgets) == 1
        assert title_widgets[0].accessibleName() == long_title
        assert title_widgets[0].toolTip() == long_title

        qtbot.mouseClick(buttons[0], Qt.MouseButton.LeftButton)
        qtbot.wait(50)
        lp = window.pages["practice"].panels["listening"]
        assert lp.session.attempt_id == draft_aid
        assert lp.mode == "strict" and lp.session.mode == "strict"
        assert lp.session.answers == {0: 2}
        assert window.db.latest_completed_attempt(l_mid)["id"] == completed_aid
    finally:
        window.close()
        apply_theme(app, 1.0)
        qtbot.wait(20)


def test_review_reading_wrong_question_opens_clicked_ordinal_without_polluting_state(qtbot, tmp_path):
    """Review -> reading wrong question lands on the clicked ordinal without polluting drafts or normal reading."""
    from PySide6.QtWidgets import QFrame, QLabel, QPushButton

    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.resize(1040, 720)
    window.show()
    practice = window.pages["practice"]
    panel = practice.panels["reading"]

    def submit_missing(mid: str, miss_index: int) -> tuple[str, int, dict]:
        window.open_material("reading", mid, mode="assisted")
        aid = panel.session.attempt_id
        missed_choice = 0
        missed_question = None
        for idx, question in enumerate(panel.material["questions"]):
            correct = int(question["correct"])
            if idx == miss_index:
                choice = (correct + 1) % len(question["choices"])
                missed_choice = choice
                missed_question = question
            else:
                choice = correct
            panel.session.select(idx, choice)
        panel.session.save()
        panel._submit()
        return aid, missed_choice, missed_question

    # Attempt 1 on reading-quiet-boredom: only miss Q2 (ordinal=1)
    aid_boredom_q2, wrong_q2, q2_meta = submit_missing("reading-quiet-boredom", 1)
    # Attempt 2 on reading4-walking-thinking: only miss Q3 (ordinal=2)
    aid_lib_q3, wrong_q3, q3_lib_meta = submit_missing("reading4-walking-thinking", 2)
    # Attempt 3 on reading-quiet-boredom: only miss Q3 (ordinal=2)
    aid_boredom_q3, wrong_q3_b, q3_boredom_meta = submit_missing("reading-quiet-boredom", 2)

    # Create an unfinished draft on reading-quiet-boredom at Q1 (current_index=0)
    window.open_material("reading", "reading-quiet-boredom", mode="assisted")
    draft_aid = panel.session.attempt_id
    assert draft_aid not in {aid_boredom_q2, aid_boredom_q3}
    draft_q1_choice = int(panel.material["questions"][0]["correct"])
    panel._buttons[draft_q1_choice].click()
    panel._save_progress()
    assert panel.current_index == 0
    assert window.db.reading_progress("reading-quiet-boredom")["last_question"] == 0

    def click_wrong_card(title: str, ordinal: int):
        window.go("review")
        review = window.pages["review"]
        review.tabs.setCurrentIndex(2)
        qtbot.wait(30)
        cards = [
            card for card in review.reading_tab.findChildren(QFrame)
            if card.objectName() == "card"
            and any(lb.text() == title for lb in card.findChildren(QLabel))
            and any(lb.text() == f"第 {ordinal + 1} 题" for lb in card.findChildren(QLabel))
        ]
        assert len(cards) == 1
        action = next(b for b in cards[0].findChildren(QPushButton) if b.text() == "回看这道题")
        action.click()
        qtbot.wait(30)

    boredom_title = window.db.get_material("reading-quiet-boredom")["title"]
    lib_title = window.db.get_material("reading4-walking-thinking")["title"]

    # 1. Click Q2 of reading-quiet-boredom -> lands on index 1 with original answer & explanation
    click_wrong_card(boredom_title, 1)
    assert window.stack.currentWidget() is practice
    assert practice.tabs.currentWidget() is panel
    assert panel.review_mode is True
    assert panel.material["id"] == "reading-quiet-boredom"
    assert panel.result["id"] == aid_boredom_q2
    assert panel.current_index == 1
    assert panel.counter.text() == f"2 / {len(panel.material['questions'])}"
    assert panel._group.checkedId() == wrong_q2
    q_texts = [lb.text() for lb in panel.qbody.findChildren(QLabel)]
    assert any(q2_meta["prompt"] in t for t in q_texts)
    assert any((q2_meta.get("explanation") or "") in t for t in q_texts)
    assert any("答错" == t for t in q_texts)

    # 2. Click Q3 of reading4-walking-thinking (different material & ordinal)
    click_wrong_card(lib_title, 2)
    assert panel.review_mode is True
    assert panel.material["id"] == "reading4-walking-thinking"
    assert panel.result["id"] == aid_lib_q3
    assert panel.current_index == 2
    assert panel.counter.text() == f"3 / {len(panel.material['questions'])}"
    assert panel._group.checkedId() == wrong_q3
    lib_texts = [lb.text() for lb in panel.qbody.findChildren(QLabel)]
    assert any(q3_lib_meta["prompt"] in t for t in lib_texts)

    # 3. Click Q3 of reading-quiet-boredom (same material, different attempt & ordinal)
    click_wrong_card(boredom_title, 2)
    assert panel.review_mode is True
    assert panel.material["id"] == "reading-quiet-boredom"
    assert panel.result["id"] == aid_boredom_q3
    assert panel.current_index == 2
    assert panel._group.checkedId() == wrong_q3_b
    b3_texts = [lb.text() for lb in panel.qbody.findChildren(QLabel)]
    assert any(q3_boredom_meta["prompt"] in t for t in b3_texts)

    # 4. Closing / saving progress during review does NOT pollute reading_progress or unfinished draft
    panel._save_progress()
    assert window.db.reading_progress("reading-quiet-boredom")["last_question"] == 0

    # Normal review without question_index starts at Q1 (not stuck on Q3)
    window.open_material("reading", "reading-quiet-boredom", attempt_id=aid_boredom_q2, review=True)
    assert panel.review_mode is True
    assert panel.result["id"] == aid_boredom_q2
    assert panel.current_index == 0

    # Resuming unfinished draft preserves its own current_index=0 and saved answer
    window.open_material("reading", "reading-quiet-boredom", attempt_id=draft_aid)
    assert panel.review_mode is False
    assert panel.session is not None and panel.session.attempt_id == draft_aid
    assert panel.current_index == 0
    assert panel.session.answers == {0: draft_q1_choice}

    # Normal reading on reading4-walking-thinking still persists navigation progress
    window.open_material("reading", "reading4-walking-thinking", mode="assisted")
    assert panel.review_mode is False
    assert panel.current_index == 0
    panel._go(1)
    assert panel.current_index == 1
    assert window.db.reading_progress("reading4-walking-thinking")["last_question"] == 1
    window.open_material("reading", "reading4-walking-thinking", mode="assisted")
    assert panel.current_index == 1
    window.close()


def test_review_listening_wrong_question_anchors_target_without_autoplay_or_seek(qtbot, tmp_path):
    """Review -> listening wrong question locates the target question block & review anchor without autoplay/seek."""
    from PySide6.QtWidgets import QFrame, QLabel, QPushButton

    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.resize(960, 520)
    window.show()
    practice = window.pages["practice"]
    panel = practice.panels["listening"]

    def submit_listening_missing(mid: str, miss_index: int) -> str:
        window.open_material("listening", mid, mode="assisted")
        aid = panel.session.attempt_id
        for idx, question in enumerate(panel.material["questions"]):
            correct = int(question["correct"])
            choice = (correct + 1) % len(question["choices"]) if idx == miss_index else correct
            panel.blocks[idx].group.button(choice).click()
        panel._submit()
        return aid

    aid_q4 = submit_listening_missing("listening-urban-trees", 3)
    aid_q3 = submit_listening_missing("listening-urban-trees", 2)

    # Create an unfinished draft with saved position to ensure review does not pollute it
    window.open_material("listening", "listening-urban-trees", mode="assisted")
    draft_aid = panel.session.attempt_id
    qtbot.waitUntil(panel._can_seek_media, timeout=5000)
    panel._seek(12000)

    trees_title = window.db.get_material("listening-urban-trees")["title"]

    def click_listening_wrong(ordinal: int):
        window.go("review")
        review = window.pages["review"]
        review.tabs.setCurrentIndex(1)
        qtbot.wait(30)
        cards = [
            card for card in review.listening_tab.findChildren(QFrame)
            if card.objectName() == "card"
            and any(lb.text() == trees_title for lb in card.findChildren(QLabel))
            and any(lb.text() == f"第 {ordinal + 1} 题" for lb in card.findChildren(QLabel))
        ]
        assert len(cards) == 1
        action = next(b for b in cards[0].findChildren(QPushButton) if b.text() == "回看这道题")
        action.click()
        qtbot.wait(60)

    # 1. Click Q4 (ordinal=3) -> anchors to question-3, scrolls left question block into view, no autoplay/seek
    click_listening_wrong(3)
    assert window.stack.currentWidget() is practice
    assert practice.tabs.currentWidget() is panel
    assert panel.review_mode is True
    assert panel.result["id"] == aid_q4
    assert panel._review_focus_ordinal == 3
    assert 'name="question-3"' in panel.review.toHtml() or "name='question-3'" in panel.review.toHtml()
    assert not panel.player.isPlaying()
    assert panel._effective_position() == 0
    assert panel.player.position() == 0
    if panel.qscroll.verticalScrollBar().maximum() > 0:
        assert panel.qscroll.verticalScrollBar().value() > 0
    if panel.review.verticalScrollBar().maximum() > 0:
        assert panel.review.verticalScrollBar().value() > 0

    # 2. Click Q3 (ordinal=2) -> switches to attempt aid_q3 and anchors to question-2
    click_listening_wrong(2)
    assert panel.review_mode is True
    assert panel.result["id"] == aid_q3
    assert panel._review_focus_ordinal == 2
    assert not panel.player.isPlaying()
    assert panel._effective_position() == 0

    # 3. Normal review without question_index clears focus ordinal & resets scroll to top
    window.open_material("listening", "listening-urban-trees", attempt_id=aid_q4, review=True)
    qtbot.wait(30)
    assert panel.review_mode is True
    assert panel._review_focus_ordinal is None
    assert panel.review.verticalScrollBar().value() == 0

    # 4. Resuming unfinished draft keeps its saved position_ms=12000 and clears review focus
    window.open_material("listening", "listening-urban-trees", attempt_id=draft_aid, mode="assisted")
    qtbot.wait(30)
    assert panel.review_mode is False
    assert panel.session is not None and panel.session.attempt_id == draft_aid
    assert panel._review_focus_ordinal is None
    assert panel.session.position_ms == 12000
    window.close()


def test_review_level_switch_refreshes_vocab_only_preserving_tab_wrongs_and_drafts(qtbot, tmp_path):
    """Switching exam level on ReviewPage immediately aligns due-vocab stats without touching tabs, wrongs, or drafts."""
    from PySide6.QtWidgets import QFrame, QLabel

    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)

    # Seed 1 extra original CET6 card (5 total) and rate 1 CET4 card "again" so both levels have distinct stats.
    window.db.ingest_cards(
        "level\tword\tipa\tgloss_line\tsource\tpdf_page\n"
        "CET6\tcalibrate\t/ˈkælɪbreɪt/\t校准；微调标准\t自编示范\t\n"
    )
    cet4_card = window.db.cards("CET4", now=10**10)[0]
    window.db.rate_card(cet4_card["id"], "again")

    cet6_stats = window.db.vocabulary_stats("CET6")
    cet4_stats = window.db.vocabulary_stats("CET4")
    assert cet6_stats["total"] == 5 and cet6_stats["due"] == 5 and cet6_stats["misses"] == 0
    assert cet4_stats["total"] == 4 and cet4_stats["due"] == 3 and cet4_stats["misses"] == 1

    # Seed completed wrong answers across BOTH CET6 and CET4 reading materials.
    practice = window.pages["practice"]
    reading = practice.panels["reading"]
    for mid in ("reading-quiet-boredom", "reading4-walking-thinking"):
        window.open_material("reading", mid, mode="assisted")
        for idx, question in enumerate(reading.material["questions"]):
            correct = int(question["correct"])
            choice = (correct + 1) % len(question["choices"]) if idx == 0 else correct
            reading.session.select(idx, choice)
        reading.session.save()
        reading._submit()

    # Keep active in-progress practice sessions/drafts (reading answer + writing draft text).
    window.open_material("reading", "reading-quiet-boredom", mode="assisted")
    reading_draft_aid = reading.session.attempt_id
    reading.session.select(0, 1)
    reading._save_progress()

    window.open_material("writing", "writing-failure-learning", mode="assisted")
    writing = practice.panels["writing"]
    writing_draft_aid = writing.session.attempt_id
    writing.editor.setPlainText("Unsaved review-switch writing draft.")

    def vocab_texts() -> str:
        return " ".join(lb.text() for lb in window.pages["review"].vocab_tab.findChildren(QLabel))

    def reading_wrong_cards() -> list[QFrame]:
        return [
            card for card in window.pages["review"].reading_tab.findChildren(QFrame)
            if card.objectName() == "card"
        ]

    # Enter ReviewPage on CET6: shows CET6 stats (5 cards).
    window.go("review")
    qtbot.wait(30)
    review = window.pages["review"]
    assert window.stack.currentWidget() is review
    assert review.tabs.currentIndex() == 0
    t_cet6 = vocab_texts()
    assert f"到期 {cet6_stats['due']} 张" in t_cet6
    assert f"错词 {cet6_stats['misses']} 张" in t_cet6
    assert f"共 {cet6_stats['total']} 张 · 已复习 {cet6_stats['reviews']} 次" in t_cet6

    # Switch level to CET4 while staying on ReviewPage tab 0 -> updates immediately.
    window.level_combo.setCurrentText("CET4")
    qtbot.wait(30)
    assert window.stack.currentWidget() is review
    assert review.tabs.currentIndex() == 0
    t_cet4 = vocab_texts()
    assert f"共 {cet4_stats['total']} 张 · 已复习 {cet4_stats['reviews']} 次" in t_cet4
    assert f"到期 {cet4_stats['due']} 张" in t_cet4
    assert f"错词 {cet4_stats['misses']} 张" in t_cet4
    assert "CET4" in t_cet4 and "CET6" not in t_cet4
    assert "共 5 张" not in t_cet4

    # Switch to Reading Wrong tab (index 2), then switch level back to CET6:
    # selected tab and all-level wrong-answer cards stay intact without rebuild, while vocab tab aligns to CET6.
    review.tabs.setCurrentIndex(2)
    qtbot.wait(20)
    before_wrong_cards = reading_wrong_cards()
    assert len(before_wrong_cards) == 2
    before_wrong_text = " ".join(lb.text() for c in before_wrong_cards for lb in c.findChildren(QLabel))
    assert "CET6" in before_wrong_text and "CET4" in before_wrong_text

    window.level_combo.setCurrentText("CET6")
    qtbot.wait(30)
    assert review.tabs.currentIndex() == 2
    after_wrong_cards = reading_wrong_cards()
    assert after_wrong_cards == before_wrong_cards
    t_back_cet6 = vocab_texts()
    assert "CET6" in t_back_cet6 and "CET4" not in t_back_cet6
    assert f"到期 {cet6_stats['due']} 张" in t_back_cet6
    assert f"错词 {cet6_stats['misses']} 张" in t_back_cet6
    assert f"共 {cet6_stats['total']} 张 · 已复习 {cet6_stats['reviews']} 次" in t_back_cet6

    # Switch back to CET4 once more from tab 0 to verify round-trip stability.
    review.tabs.setCurrentIndex(0)
    window.level_combo.setCurrentText("CET4")
    qtbot.wait(30)
    t_roundtrip_cet4 = vocab_texts()
    assert "CET4" in t_roundtrip_cet4 and "CET6" not in t_roundtrip_cet4
    assert f"共 {cet4_stats['total']} 张 · 已复习 {cet4_stats['reviews']} 次" in t_roundtrip_cet4

    # Active practice drafts and answering state remain untouched.
    assert reading.session is not None and reading.session.attempt_id == reading_draft_aid
    assert reading.session.answers == {0: 1}
    assert writing.session is not None and writing.session.attempt_id == writing_draft_aid
    assert writing.editor.toPlainText() == "Unsaved review-switch writing draft."
    window.close()


def test_progress_level_switch_refreshes_stats_empty_state_and_preserves_db_and_drafts(qtbot, tmp_path):
    """Switching exam level on ProgressPage refreshes metrics, tables, chart and next action without mutating DB or drafts."""
    window = MainWindow(tmp_path)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)

    practice = window.pages["practice"]
    reading = practice.panels["reading"]
    progress = window.pages["progress"]

    def submit_reading(mid: str, mode: str) -> None:
        window.open_material("reading", mid, mode=mode)
        for idx, question in enumerate(reading.material["questions"]):
            reading.session.select(idx, int(question["correct"]))
        reading.session.save()
        reading._submit()

    def kind_row(label_text: str) -> tuple[str, str]:
        for r in range(progress.kind_table.rowCount()):
            if progress.kind_table.item(r, 0).text() == label_text:
                return progress.kind_table.item(r, 1).text(), progress.kind_table.item(r, 2).text()
        raise AssertionError(f"missing kind row {label_text}")

    def attempts_snapshot() -> list[tuple]:
        rows = window.db.conn.execute(
            "SELECT id, material_id, kind, mode, level, status, score, total, draft_json FROM attempts ORDER BY id"
        ).fetchall()
        return [tuple(row) for row in rows]

    # 1) Only submit 1 CET6 reading (strict), plus keep an active unfinished writing draft.
    submit_reading("reading-quiet-boredom", mode="strict")
    window.open_material("writing", "writing-failure-learning", mode="assisted")
    writing = practice.panels["writing"]
    writing_draft_aid = writing.session.attempt_id
    writing.editor.setPlainText("Unfinished progress-switch writing draft.")

    # Enter ProgressPage on CET6: completed=1, independent=1, assisted=0, 1 recent row, CET6 next action.
    window.go("progress")
    qtbot.wait(30)
    assert window.stack.currentWidget() is progress
    assert progress.m_completed.value.text() == "1"
    assert progress.m_independent.value.text() == "1"
    assert progress.m_assisted.value.text() == "0"
    assert progress.m_streak.value.text() == "1"
    assert progress.recent_table.rowCount() == 1
    assert progress.recent_table.item(0, 1).text() == "The Quiet Power of Boredom"
    assert "（CET6）" in progress.next_hint.text()
    assert sum(item["count"] for item in progress.chart.data) == 1
    assert kind_row("阅读")[0] == "1"

    before_attempts = attempts_snapshot()

    # Switch to CET4 while staying on ProgressPage -> immediately shows CET4 empty state.
    window.level_combo.setCurrentText("CET4")
    qtbot.wait(30)
    assert window.stack.currentWidget() is progress
    assert progress.m_completed.value.text() == "0"
    assert progress.m_independent.value.text() == "0"
    assert progress.m_assisted.value.text() == "0"
    assert progress.m_streak.value.text() == "0"
    assert progress.recent_table.rowCount() == 0
    assert "（CET4）" in progress.next_hint.text() and "（CET6）" not in progress.next_hint.text()
    assert sum(item["count"] for item in progress.chart.data) == 0
    assert kind_row("阅读")[0] == "0"

    # Round-trip back to CET6 while staying on ProgressPage -> restores CET6 stats.
    window.level_combo.setCurrentText("CET6")
    qtbot.wait(30)
    assert progress.m_completed.value.text() == "1"
    assert progress.recent_table.rowCount() == 1
    assert "（CET6）" in progress.next_hint.text()
    assert attempts_snapshot() == before_attempts

    # 2) Add distinct CET4 activity (2 assisted readings) and verify CET6 <-> CET4 round-trip on ProgressPage.
    submit_reading("reading4-walking-thinking", mode="assisted")
    submit_reading("reading4-walking-thinking", mode="assisted")
    # Re-open writing draft to verify it stays intact during level switches.
    window.open_material("writing", "writing-failure-learning", attempt_id=writing_draft_aid, mode="assisted")
    writing.editor.setPlainText("Unfinished progress-switch writing draft.")

    window.go("progress")
    qtbot.wait(30)
    assert window.level == "CET6"
    assert progress.m_completed.value.text() == "1"
    assert progress.m_independent.value.text() == "1"
    assert progress.m_assisted.value.text() == "0"
    assert progress.recent_table.rowCount() == 1
    assert "（CET6）" in progress.next_hint.text()

    after_seed_attempts = attempts_snapshot()

    window.level_combo.setCurrentText("CET4")
    qtbot.wait(30)
    assert progress.m_completed.value.text() == "2"
    assert progress.m_independent.value.text() == "0"
    assert progress.m_assisted.value.text() == "2"
    assert progress.m_streak.value.text() == "1"
    assert progress.recent_table.rowCount() == 2
    assert progress.recent_table.item(0, 1).text() == window.db.get_material("reading4-walking-thinking")["title"]
    assert "（CET4）" in progress.next_hint.text()
    assert sum(item["count"] for item in progress.chart.data) == 2
    assert kind_row("阅读")[0] == "2"

    window.level_combo.setCurrentText("CET6")
    qtbot.wait(30)
    assert progress.m_completed.value.text() == "1"
    assert progress.m_independent.value.text() == "1"
    assert progress.m_assisted.value.text() == "0"
    assert progress.recent_table.rowCount() == 1
    assert progress.recent_table.item(0, 1).text() == "The Quiet Power of Boredom"
    assert "（CET6）" in progress.next_hint.text()
    assert sum(item["count"] for item in progress.chart.data) == 1

    # DB history/drafts and active practice draft remain completely untouched.
    assert attempts_snapshot() == after_seed_attempts
    assert writing.session is not None and writing.session.attempt_id == writing_draft_aid
    assert writing.editor.toPlainText() == "Unfinished progress-switch writing draft."
    window.close()


def test_library_backup_flushes_active_drafts_and_handles_cancel_and_flush_failure(qtbot, tmp_path, monkeypatch):
    """LibraryPage._backup flushes unflushed writing/reading drafts before SQLite snapshot, skips on cancel, and aborts on flush failure."""
    import json
    import sqlite3
    from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton
    from cet_sprint.db import Database

    data_dir = tmp_path / "live_data"
    window = MainWindow(data_dir)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)

    practice = window.pages["practice"]
    reading = practice.panels["reading"]
    writing = practice.panels["writing"]

    # Seed one completed reading attempt first to verify submitted history is never altered.
    window.open_material("reading", "reading4-walking-thinking", mode="assisted")
    completed_aid = reading.session.attempt_id
    for idx, q in enumerate(reading.material["questions"]):
        reading.session.select(idx, int(q["correct"]))
    reading.session.save()
    reading._submit()
    completed_before = dict(window.db.get_attempt(completed_aid))

    # Open active writing draft, pause autosave timer, type text without flushing to DB.
    window.open_material("writing", "writing-failure-learning", mode="assisted")
    writing._save_timer.stop()
    writing_aid = writing.session.attempt_id
    latest_text = "Unflushed writing draft that must enter backup ZIP."
    writing.editor.setPlainText(latest_text)

    # Open active reading draft, pause autosave timer, record in-memory answer without flushing to DB.
    window.open_material("reading", "reading-quiet-boredom", mode="assisted")
    reading._save_timer.stop()
    reading_aid = reading.session.attempt_id
    reading.session.select(0, 2)

    # Verify both inputs are genuinely NOT yet flushed to SQLite before export.
    assert json.loads(window.db.get_attempt(writing_aid)["draft_json"]).get("text", "") == ""
    assert json.loads(window.db.get_attempt(reading_aid)["draft_json"]).get("answers", {}) == {}

    window.go("library")
    qtbot.wait(30)
    library = window.pages["library"]
    export_btn = next(b for b in library.findChildren(QPushButton) if b.text() == "导出备份")

    infos: list[tuple[str, str]] = []
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(QMessageBox, "information", lambda _p, title, text: infos.append((title, text)))
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: warnings.append((title, text)))

    # 1) Cancel file dialog: must NOT call _flush_active_sessions and must NOT create ZIP.
    flush_calls = 0
    real_flush = window._flush_active_sessions

    def spy_flush():
        nonlocal flush_calls
        flush_calls += 1
        return real_flush()

    monkeypatch.setattr(window, "_flush_active_sessions", spy_flush)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: ("", ""))
    export_btn.click()
    assert flush_calls == 0
    assert infos == [] and warnings == []
    assert json.loads(window.db.get_attempt(writing_aid)["draft_json"]).get("text", "") == ""
    assert json.loads(window.db.get_attempt(reading_aid)["draft_json"]).get("answers", {}) == {}

    # 2) Flush failure: shows existing failure warning, does NOT create ZIP, does NOT report success.
    failed_zip = tmp_path / "should_not_exist.zip"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(failed_zip), "Zip 备份 (*.zip)"))
    monkeypatch.setattr(
        window,
        "_flush_active_sessions",
        lambda: (_ for _ in ()).throw(sqlite3.OperationalError("simulated flush error")),
    )
    export_btn.click()
    assert not failed_zip.exists()
    assert infos == []
    assert len(warnings) == 1 and warnings[0][0] == "备份失败" and "simulated flush error" in warnings[0][1]

    # 3) Valid export path: flushes active drafts before SQLite snapshot; restored ZIP contains latest drafts.
    monkeypatch.setattr(window, "_flush_active_sessions", spy_flush)
    ok_zip = tmp_path / "real_backup.zip"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(ok_zip), "Zip 备份 (*.zip)"))
    export_btn.click()
    assert flush_calls == 1
    assert ok_zip.is_file()
    assert len(infos) == 1 and infos[0][0] == "备份完成"

    restore_dir = tmp_path / "restored_data"
    Database.restore_backup(ok_zip, restore_dir)
    with Database(restore_dir / "study.sqlite3") as restored_db:
        w_row = restored_db.get_attempt(writing_aid)
        assert w_row is not None and w_row["status"] == "in_progress"
        assert json.loads(w_row["draft_json"])["text"] == latest_text

        r_row = restored_db.get_attempt(reading_aid)
        assert r_row is not None and r_row["status"] == "in_progress"
        assert json.loads(r_row["draft_json"])["answers"] == {"0": 2}

        c_row = restored_db.get_attempt(completed_aid)
        assert c_row is not None and c_row["status"] == "completed"
        assert c_row["score"] == completed_before["score"]
        assert c_row["completed_at"] == completed_before["completed_at"]

    window.close()


def test_writing_starter_sentence_word_count_rules():
    from cet_sprint.ui.writing import count_writing_words

    starter = "Curiosity is a lifelong habit."
    # Without starter_sentence: exact original count.
    assert count_writing_words("Curiosity is a lifelong habit. I keep learning.", "") == (8, False)
    # Continuation only.
    assert count_writing_words("I keep learning.", starter) == (3, False)
    # Full starter + continuation -> deducted once.
    assert count_writing_words("Curiosity is a lifelong habit. I keep learning.", starter) == (3, True)
    # Leading/trailing/internal whitespace differences allowed.
    assert count_writing_words("  \nCuriosity   is\ta\nlifelong  habit.\nI keep learning.  ", starter) == (3, True)
    # Starter alone -> 0 words.
    assert count_writing_words("Curiosity is a lifelong habit.", starter) == (0, True)
    # Repeated twice -> deducted ONLY once.
    assert count_writing_words(
        "Curiosity is a lifelong habit. Curiosity is a lifelong habit. I keep learning.", starter
    ) == (8, True)
    # Incomplete starter -> not deducted.
    assert count_writing_words("Curiosity is a lifelong", starter) == (4, False)
    assert count_writing_words("Curiosity is a lifelong habit", starter) == (5, False)
    # Case or punctuation mismatch -> conservative boundary, not deducted.
    assert count_writing_words("curiosity is a lifelong habit. I keep learning.", starter) == (8, False)
    assert count_writing_words("Curiosity is a lifelong habit, I keep learning.", starter) == (8, False)
    # Spliced into a longer word -> not deducted.
    assert count_writing_words("Curiosity is a lifelong habitual learner.", "Curiosity is a lifelong habit") == (6, False)
    # Appears only in middle/later text -> not deducted.
    assert count_writing_words("Indeed, Curiosity is a lifelong habit. I keep learning.", starter) == (9, False)
    # Glued without whitespace boundary -> not deducted.
    assert count_writing_words("Curiosity is a lifelong habit.I keep learning.", starter) == (8, False)


def test_writing_starter_sentence_ui_modes_reopen_and_prompt_switch(qtbot, tmp_path, monkeypatch):
    """Starter sentence UI shows rule clearly, counts consistently across modes/reopen, preserves raw input, and clears on switch."""
    import json
    from PySide6.QtWidgets import QMessageBox
    from cet_sprint.content import import_material

    data_dir = tmp_path / "starter_ui_data"
    window = MainWindow(data_dir)
    qtbot.addWidget(window)
    window.resize(1180, 820)
    window.show()
    qtbot.wait(100)

    starter = "Curiosity is a lifelong habit."
    pack_path = tmp_path / "starter-writing.json"
    pack_path.write_text(
        json.dumps(
            {
                "id": "writing-starter-demo",
                "level": "CET6",
                "title": "Curiosity as a Habit",
                "prompt": "Write a short essay continuing from the given opening sentence.",
                "starter_sentence": starter,
                "minutes": 30,
                "min_words": 120,
                "outline": ["Explain why curiosity matters."],
                "rubric": ["任务完成", "组织连贯", "语言准确"],
                "sample": "Curiosity is a lifelong habit. I keep learning every day.",
                "source": "Synthetic",
                "license": "original",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    import_material(window.db, window.content_dir, pack_path, "writing")

    wp = window.pages["practice"].panels["writing"]
    window.open_material("writing", "writing-starter-demo", mode="assisted")
    qtbot.wait(40)

    # Starter box visible in wide window, editor starts empty (no auto-insertion).
    assert wp.starter_box.isVisible()
    assert wp.starter_text.text() == starter
    assert "扣减一次" in wp.starter_rule.text()
    assert wp.editor.toPlainText() == ""
    assert wp.words.text() == "0 词"
    assert wp.starter_box.width() <= wp.width()

    # Continuation only -> 3 words.
    wp.editor.setPlainText("I keep learning.")
    assert wp.words.text() == "3 词"

    # Full starter + continuation -> still 3 words, raw editor text completely untouched.
    raw_input = "Curiosity is a lifelong habit. I keep learning."
    wp.editor.setPlainText(raw_input)
    assert wp.words.text() == "3 词"
    assert wp.editor.toPlainText() == raw_input

    # Narrow window (900x620) keeps starter box visible and within viewport width.
    window.resize(900, 620)
    qtbot.wait(40)
    assert wp.starter_box.isVisible()
    assert wp.starter_box.width() <= wp.width()

    # Save draft, close and reopen -> raw input & 3-word count preserved.
    draft_aid = wp.session.attempt_id
    wp._save()
    wp._close()
    window.open_material("writing", "writing-starter-demo", attempt_id=draft_aid, mode="assisted")
    qtbot.wait(30)
    assert wp.editor.toPlainText() == raw_input
    assert wp.words.text() == "3 词"
    assert json.loads(window.db.get_attempt(draft_aid)["draft_json"])["text"] == raw_input

    # Submit -> review mode keeps exact raw input and 3-word count; reopening review also consistent.
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    wp._submit()
    qtbot.wait(30)
    assert wp.review_mode is True
    assert wp.words.text() == "3 词"
    assert wp.editor.toPlainText() == raw_input
    assert json.loads(window.db.get_attempt(draft_aid)["draft_json"])["text"] == raw_input

    wp._close()
    window.open_material("writing", "writing-starter-demo", attempt_id=draft_aid, review=True)
    qtbot.wait(30)
    assert wp.review_mode is True
    assert wp.starter_box.isVisible()
    assert wp.editor.toPlainText() == raw_input
    assert wp.words.text() == "3 词"

    # Strict mode: outline/sample hidden, starter sentence still visible, count consistent.
    wp._close()
    window.open_material("writing", "writing-starter-demo", mode="strict")
    qtbot.wait(30)
    assert wp.mode == "strict"
    assert not wp.side.isVisible()
    assert wp.starter_box.isVisible()
    assert wp.starter_text.text() == starter
    wp.editor.setPlainText(raw_input)
    assert wp.words.text() == "3 词"

    # Switch to old prompt WITHOUT starter_sentence -> starter box hidden/cleared, original count (8 words).
    window.open_material("writing", "writing-failure-learning", mode="assisted")
    qtbot.wait(30)
    assert not wp.starter_box.isVisible()
    assert wp.starter_text.text() == ""
    assert wp.starter_rule.text() == ""
    wp.editor.setPlainText(raw_input)
    assert wp.words.text() == "8 词"
    window.close()


def test_writing_sample_renders_plain_text_verbatim(qtbot, tmp_path, monkeypatch):
    """Reference sample displays & and literal tags verbatim as PlainText across modes, narrow viewport, legacy and empty prompts."""
    import json
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QMessageBox
    from cet_sprint.content import import_material

    data_dir = tmp_path / "sample_plain_data"
    window = MainWindow(data_dir)
    qtbot.addWidget(window)
    window.resize(900, 620)
    window.show()
    qtbot.wait(80)

    literal_sample = "Tom & Sam study <b>literal tags</b>."
    literal_pack = tmp_path / "writing-literal-sample.json"
    literal_pack.write_text(
        json.dumps(
            {
                "id": "writing-literal-sample",
                "level": "CET6",
                "title": "Literal Markup Sample",
                "prompt": "Write a short paragraph on study habits.",
                "minutes": 30,
                "min_words": 60,
                "outline": ["State your point."],
                "rubric": ["任务完成", "组织连贯", "语言准确"],
                "sample": literal_sample,
                "source": "Synthetic",
                "license": "original",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    empty_pack = tmp_path / "writing-empty-sample.json"
    empty_pack.write_text(
        json.dumps(
            {
                "id": "writing-empty-sample",
                "level": "CET6",
                "title": "Empty Sample Prompt",
                "prompt": "Write a short paragraph on daily routines.",
                "minutes": 30,
                "min_words": 60,
                "outline": ["Outline point."],
                "rubric": ["任务完成", "组织连贯", "语言准确"],
                "sample": "",
                "source": "Synthetic",
                "license": "original",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    import_material(window.db, window.content_dir, literal_pack, "writing")
    import_material(window.db, window.content_dir, empty_pack, "writing")

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    wp = window.pages["practice"].panels["writing"]

    def _sample_body_label() -> QLabel:
        item = wp.sample_card.body.itemAt(1)
        assert item is not None and isinstance(item.widget(), QLabel)
        return item.widget()

    # 1. Strict mode with literal HTML/ampersand sample in narrow 900x620 window.
    window.open_material("writing", "writing-literal-sample", mode="strict")
    qtbot.wait(40)
    assert window.width() == 900 and window.height() == 620
    assert not wp.sample_card.isVisible()
    wp.editor.setPlainText("Consistent practice helps learners improve steadily.")
    wp._submit()
    qtbot.wait(40)
    assert wp.review_mode is True
    assert wp.result is not None and wp.result["score"] is None
    assert wp.mode_badge.text() == "已提交 · 未自评"
    assert wp.sample_card.isVisible()
    assert wp.sample_card.width() <= wp.width()

    lbl = _sample_body_label()
    assert lbl.textFormat() == Qt.TextFormat.PlainText
    assert lbl.wordWrap() is True
    assert bool(lbl.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse)
    lbl.setSelection(0, len(literal_sample))
    assert lbl.selectedText() == literal_sample

    # 2. Switch to built-in legacy prompt (normal sample): hidden before submit, plain text after submit.
    window.open_material("writing", "writing-failure-learning", mode="assisted")
    qtbot.wait(40)
    assert not wp.sample_card.isVisible()
    legacy_sample = wp.material["sample"]
    assert legacy_sample
    wp.editor.setPlainText("Failure teaches patience and sharper judgment.")
    wp._submit()
    qtbot.wait(40)
    assert wp.result is not None and wp.result["score"] is None
    assert wp.sample_card.isVisible()
    legacy_lbl = _sample_body_label()
    assert legacy_lbl.textFormat() == Qt.TextFormat.PlainText
    assert legacy_lbl.wordWrap() is True
    assert bool(legacy_lbl.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse)
    legacy_lbl.setSelection(0, len(legacy_sample))
    assert legacy_lbl.selectedText() == legacy_sample

    # 3. Switch to empty-sample prompt: hidden before submit, shows empty-sample hint after submit.
    window.open_material("writing", "writing-empty-sample", mode="assisted")
    qtbot.wait(40)
    assert not wp.sample_card.isVisible()
    wp.editor.setPlainText("Morning walks help me organize my thoughts.")
    wp._submit()
    qtbot.wait(40)
    assert wp.result is not None and wp.result["score"] is None
    assert wp.sample_card.isVisible()
    empty_lbl = _sample_body_label()
    assert empty_lbl.textFormat() == Qt.TextFormat.PlainText
    assert empty_lbl.wordWrap() is True
    assert bool(empty_lbl.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse)
    empty_lbl.setSelection(0, len("本题未提供范文。"))
    assert empty_lbl.selectedText() == "本题未提供范文。"
    window.close()


def test_cross_dir_backup_restore_and_restart_qt_loads_and_decodes_audio(qtbot, tmp_path):
    import json
    import shutil
    from pathlib import Path

    from PySide6.QtCore import QUrl

    from cet_sprint.content import import_material
    from cet_sprint.db import Database
    from cet_sprint.ui.listening import READY_STATUSES

    dir_a = tmp_path / "dir_a"
    dir_b = tmp_path / "dir_b"
    backup_zip = tmp_path / "cross_dir_backup.zip"

    # Build a second listening pack using the exact same filename 'listening-demo.wav'
    # as the bundled demo pack, but with a distinct 3-second synthetic WAV.
    extra_src = tmp_path / "extra_src"
    extra_src.mkdir(parents=True)
    _write_wav(extra_src / "listening-demo.wav", 3)
    extra_json = extra_src / "extra-listening.json"
    extra_json.write_text(
        json.dumps(
            {
                "schema": 2,
                "id": "listening-same-name-extra",
                "kind": "imported",
                "level": "CET6",
                "title": "Same Name Extra Pack",
                "audio": "listening-demo.wav",
                "duration_ms": 3000,
                "segments": [{"start_ms": 0, "end_ms": 3000, "text": "Short synthetic clip."}],
                "questions": [
                    {
                        "id": "q1",
                        "prompt": "How long is this clip?",
                        "choices": ["3 seconds", "10 seconds"],
                        "correct": 0,
                        "explanation": "Synthetic 3s clip.",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    window_a = MainWindow(dir_a)
    qtbot.addWidget(window_a)
    window_a.show()
    qtbot.wait(120)
    import_material(window_a.db, window_a.content_dir, extra_json, "listening")
    window_a.set_exam_date("2027-03-20")
    window_a.set_daily_minutes(45)
    draft_aid = window_a.db.create_attempt("listening-urban-trees", "listening", "assisted", "CET6", 3)
    window_a.db.save_draft(draft_aid, {"answers": {"0": 1}, "position_ms": 2000, "text": "", "current_index": 0})
    window_a.db.backup(backup_zip)
    window_a.close()
    qtbot.wait(50)

    # Remove original directory A completely, then restore into new directory B.
    shutil.rmtree(dir_a)
    Database.restore_backup(backup_zip, dir_b)

    # Launch fresh MainWindow on dir_b (simulating restart) and verify real Qt decoding.
    for _restart in range(2):
        window_b = MainWindow(dir_b)
        qtbot.addWidget(window_b)
        window_b.show()
        qtbot.wait(120)
        assert window_b.exam_date == "2027-03-20"
        assert window_b.daily_minutes == 45

        panel = window_b.pages["practice"].panels["listening"]
        expected_demo_audio = Path(window_b.db.get_material("listening-urban-trees")["audio_path"])
        assert expected_demo_audio.is_relative_to(dir_b / "content") and expected_demo_audio.is_file()
        window_b.open_material("listening", "listening-urban-trees", mode="assisted")
        qtbot.waitUntil(
            lambda: panel.player is not None
            and panel.player.source() == QUrl.fromLocalFile(str(expected_demo_audio))
            and panel.player.mediaStatus() in READY_STATUSES
            and panel.player.duration() > 5000,
            timeout=5000,
        )
        assert not panel.audio_error
        assert panel.session is not None
        assert panel.session.answers.get(0) == 1

        expected_extra_audio = Path(window_b.db.get_material("listening-same-name-extra")["audio_path"])
        assert expected_extra_audio.is_relative_to(dir_b / "content") and expected_extra_audio.is_file()
        assert expected_extra_audio != expected_demo_audio
        window_b.open_material("listening", "listening-same-name-extra", mode="assisted")
        qtbot.waitUntil(
            lambda: panel.player is not None
            and panel.player.source() == QUrl.fromLocalFile(str(expected_extra_audio))
            and panel.player.mediaStatus() in READY_STATUSES
            and 2500 <= panel.player.duration() <= 3500,
            timeout=5000,
        )
        assert not panel.audio_error
        window_b.close()
        qtbot.wait(50)


def test_main_window_restore_shows_user_notice_for_ambiguous_legacy_and_keeps_audio_on_failure(
    qtbot, tmp_path, monkeypatch
):
    import hashlib
    import json
    import os
    import zipfile
    from pathlib import Path

    from PySide6.QtCore import QProcess, QUrl
    from PySide6.QtWidgets import QApplication, QMessageBox

    from cet_sprint.content import import_material
    from cet_sprint.db import Database
    from cet_sprint.ui.listening import READY_STATUSES

    # 1. Build a legacy flat ZIP with two same-named listening packs (ambiguous).
    src = tmp_path / "src_amb"
    for sub, mid, title, secs in (("a", "amb-ui-1", "Ambiguous One", 2), ("b", "amb-ui-2", "Ambiguous Two", 4)):
        folder = src / sub
        folder.mkdir(parents=True)
        _write_wav(folder / "same.wav", secs)
        (folder / f"{mid}.json").write_text(
            json.dumps(
                {
                    "schema": 2,
                    "id": mid,
                    "kind": "imported",
                    "level": "CET6",
                    "title": title,
                    "audio": "same.wav",
                    "duration_ms": secs * 1000,
                    "segments": [{"start_ms": 0, "end_ms": secs * 1000, "text": title}],
                    "questions": [{"id": "q1", "prompt": "Q?", "choices": ["A", "B"], "correct": 0}],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    seed = tmp_path / "seed_amb"
    seed_db = Database(seed / "study.sqlite3")
    try:
        import_material(seed_db, seed / "content", src / "a" / "amb-ui-1.json", "listening")
        import_material(seed_db, seed / "content", src / "b" / "amb-ui-2.json", "listening")
    finally:
        seed_db.close()

    ambig_zip = tmp_path / "legacy_ambig_ui.zip"
    with zipfile.ZipFile(ambig_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(seed / "study.sqlite3", "study.sqlite3")
        zf.writestr("manifest.json", json.dumps({"app": "CET Sprint", "schema_version": 2, "created_at": 1700000000}))
        zf.write(src / "a" / "same.wav", "content/same.wav")

    notices: list[tuple[str, str, str]] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: notices.append(("warning", title, text)))
    monkeypatch.setattr(QMessageBox, "information", lambda _p, title, text: notices.append(("info", title, text)))
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, title, text: notices.append(("critical", title, text)))
    monkeypatch.setattr(QProcess, "startDetached", lambda *_a, **_kw: True)
    monkeypatch.setattr(QApplication, "quit", lambda: None)

    target_warn = tmp_path / "target_warn"
    window = MainWindow(target_warn)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(80)
    window.restore_backup(str(ambig_zip))
    window.close()
    qtbot.wait(40)

    assert len(notices) == 1
    kind, title, text = notices[0]
    assert kind == "warning"
    assert "部分音频未恢复" in title
    assert "Ambiguous One" in text and "Ambiguous Two" in text and "歧义" in text

    # Reopen after restore: unresolved material has empty audio_path and explicit UI error state.
    reopened = MainWindow(target_warn)
    qtbot.addWidget(reopened)
    reopened.show()
    qtbot.wait(80)
    assert reopened.db.get_material("amb-ui-1")["audio_path"] == ""
    reopened.open_material("listening", "amb-ui-1", mode="assisted")
    qtbot.wait(50)
    panel = reopened.pages["practice"].panels["listening"]
    assert panel.audio_error is True
    assert not panel.play_button.isEnabled()
    assert "音频缺失或恢复时未唯一匹配" in panel.status.text()
    reopened.close()
    qtbot.wait(40)

    # 2. Failure injection on study.sqlite3 replace via MainWindow.restore_backup:
    # B's existing same-ID same-name audio stays intact and decodes in Qt.
    dir_a = tmp_path / "ui_fail_a"
    dir_b = tmp_path / "ui_fail_b"
    pack_a_dir = tmp_path / "ui_pack_a"
    pack_b_dir = tmp_path / "ui_pack_b"
    pack_a_dir.mkdir()
    pack_b_dir.mkdir()
    _write_wav(pack_a_dir / "shared.wav", 2)
    _write_wav(pack_b_dir / "shared.wav", 5)
    for folder, title, secs in ((pack_a_dir, "A Pack", 2), (pack_b_dir, "B Pack", 5)):
        (folder / "pack.json").write_text(
            json.dumps(
                {
                    "schema": 2,
                    "id": "same-id-ui",
                    "kind": "imported",
                    "level": "CET6",
                    "title": title,
                    "audio": "shared.wav",
                    "duration_ms": secs * 1000,
                    "segments": [{"start_ms": 0, "end_ms": secs * 1000, "text": title}],
                    "questions": [{"id": "q1", "prompt": "Q?", "choices": ["A", "B"], "correct": 0}],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    db_a = Database(dir_a / "study.sqlite3")
    try:
        import_material(db_a, dir_a / "content", pack_a_dir / "pack.json", "listening")
        backup_a = tmp_path / "ui_backup_a.zip"
        db_a.backup(backup_a)
    finally:
        db_a.close()

    window_b = MainWindow(dir_b)
    qtbot.addWidget(window_b)
    window_b.show()
    qtbot.wait(80)
    import_material(window_b.db, window_b.content_dir, pack_b_dir / "pack.json", "listening")
    b_audio = dir_b / "content" / "same-id-ui" / "shared.wav"
    b_audio_sha = hashlib.sha256(b_audio.read_bytes()).hexdigest()

    notices.clear()
    real_replace = os.replace

    def fail_db(src_path, dst_path):
        if Path(dst_path) == dir_b / "study.sqlite3":
            raise OSError("disk full during final switch")
        return real_replace(src_path, dst_path)

    monkeypatch.setattr(os, "replace", fail_db)
    window_b.restore_backup(str(backup_a))
    monkeypatch.setattr(os, "replace", real_replace)

    assert len(notices) == 1 and notices[0][0] == "critical" and "恢复失败" in notices[0][1]
    assert hashlib.sha256(b_audio.read_bytes()).hexdigest() == b_audio_sha
    assert list((dir_b / "content").glob("restored-*")) == []

    # Qt still loads and decodes B's original 5-second audio after failed restore.
    window_b.open_material("listening", "same-id-ui", mode="assisted")
    panel_b = window_b.pages["practice"].panels["listening"]
    qtbot.waitUntil(
        lambda: panel_b.player is not None
        and panel_b.player.source() == QUrl.fromLocalFile(str(b_audio))
        and panel_b.player.mediaStatus() in READY_STATUSES
        and 4500 <= panel_b.player.duration() <= 5500,
        timeout=5000,
    )
    assert not panel_b.audio_error
    window_b.close()
    qtbot.wait(40)


@pytest.mark.parametrize(
    ("kind", "material_id", "draft_text"),
    [
        ("writing", "writing-failure-learning", "Fresh writing draft saved before close."),
        ("translation", "translation-city-study", "Fresh translation draft saved before close."),
    ],
)
def test_close_stops_writing_and_translation_timers_and_preserves_draft(
    qtbot, tmp_path, monkeypatch, kind, material_id, draft_text
):
    import json
    import sys
    from PySide6.QtWidgets import QApplication
    from cet_sprint.db import Database

    app = QApplication.instance()
    assert app is not None
    prev_quit_on_close = app.quitOnLastWindowClosed()
    unhandled: list[tuple[type[BaseException], BaseException]] = []

    def _capture(exc_type, exc_value, _exc_tb):
        unhandled.append((exc_type, exc_value))

    monkeypatch.setattr(sys, "excepthook", _capture)

    data_dir = tmp_path / f"close_{kind}_keep_loop"
    window = MainWindow(data_dir)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(60)

    window.open_material(kind, material_id, mode="assisted")
    qtbot.wait(40)
    panel = window.pages["practice"].panels[kind]
    assert panel._save_timer.isActive()
    assert panel._timer.isActive()

    # Shorten real QTimer intervals so CI verifies live event-loop teardown without 4s fixed waits.
    panel._save_timer.setInterval(40)
    panel._save_timer.start()
    panel._timer.setInterval(30)
    panel._timer.start()

    panel.editor.setFocus()
    qtbot.keyClicks(panel.editor, draft_text)
    qtbot.wait(10)
    assert panel.editor.toPlainText() == draft_text

    app.setQuitOnLastWindowClosed(False)
    try:
        window.close()
        qtbot.wait(140)
    finally:
        app.setQuitOnLastWindowClosed(prev_quit_on_close)

    assert not panel._save_timer.isActive()
    assert not panel._timer.isActive()
    assert panel.session is None
    assert unhandled == []

    # Reopen both DB and UI to verify the latest draft was persisted before close.
    db = Database(data_dir / "study.sqlite3")
    try:
        attempt = db.unfinished_attempt(material_id)
        assert attempt is not None
        assert json.loads(attempt["draft_json"])["text"] == draft_text
    finally:
        db.close()

    reopened = MainWindow(data_dir)
    qtbot.addWidget(reopened)
    reopened.show()
    qtbot.wait(60)
    reopened.open_material(kind, material_id, mode="assisted")
    qtbot.wait(40)
    reopened_panel = reopened.pages["practice"].panels[kind]
    assert reopened_panel.editor.toPlainText() == draft_text
    reopened.close()
    qtbot.wait(40)


def test_normal_close_preserves_writing_and_translation_drafts_without_errors(
    qtbot, tmp_path, monkeypatch
):
    import json
    import sys
    from PySide6.QtWidgets import QApplication
    from cet_sprint.db import Database

    app = QApplication.instance()
    assert app is not None
    prev_quit_on_close = app.quitOnLastWindowClosed()
    unhandled: list[tuple[type[BaseException], BaseException]] = []
    monkeypatch.setattr(sys, "excepthook", lambda t, v, _tb: unhandled.append((t, v)))

    for kind, material_id, draft_text in (
        ("writing", "writing-failure-learning", "Normal close writing draft."),
        ("translation", "translation-city-study", "Normal close translation draft."),
    ):
        data_dir = tmp_path / f"normal_close_{kind}"
        window = MainWindow(data_dir)
        qtbot.addWidget(window)
        window.show()
        qtbot.wait(60)

        window.open_material(kind, material_id, mode="assisted")
        qtbot.wait(40)
        panel = window.pages["practice"].panels[kind]
        panel.editor.setFocus()
        qtbot.keyClicks(panel.editor, draft_text)
        qtbot.wait(10)

        app.setQuitOnLastWindowClosed(True)
        try:
            window.close()
            qtbot.wait(60)
        finally:
            app.setQuitOnLastWindowClosed(prev_quit_on_close)

        assert not panel._save_timer.isActive()
        assert not panel._timer.isActive()
        assert panel.session is None
        assert unhandled == []

        db = Database(data_dir / "study.sqlite3")
        try:
            attempt = db.unfinished_attempt(material_id)
            assert attempt is not None
            assert json.loads(attempt["draft_json"])["text"] == draft_text
        finally:
            db.close()

        reopened = MainWindow(data_dir)
        qtbot.addWidget(reopened)
        reopened.show()
        qtbot.wait(60)
        reopened.open_material(kind, material_id, mode="assisted")
        qtbot.wait(40)
        assert reopened.pages["practice"].panels[kind].editor.toPlainText() == draft_text
        reopened.close()
        qtbot.wait(40)
