"""Qt UI smoke tests. Run headlessly through QT_QPA_PLATFORM=offscreen."""
from __future__ import annotations

from PySide6.QtCore import Qt

from cet_sprint.ui.main_window import MainWindow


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
    from PySide6.QtWidgets import QMessageBox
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
