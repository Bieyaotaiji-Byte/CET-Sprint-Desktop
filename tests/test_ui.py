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
