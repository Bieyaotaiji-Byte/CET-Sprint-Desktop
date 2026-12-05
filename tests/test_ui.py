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

    xdg = tmp_path / "xdg"
    canonical = xdg / "CET Sprint"
    nested = canonical / "CET Sprint"
    canonical.mkdir(parents=True)
    nested.mkdir(parents=True)
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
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
