"""Listening panel with assisted playback, timed hints and review."""
from __future__ import annotations

import html
import re
import sqlite3
import time

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractSlider,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..content import material_from_db
from ..session import PracticeSession
from .components import Card, ElidedLabel, button, empty_state, label, pill

CAUSES = [
    "词音不熟",
    "连读或弱读",
    "关键信息遗漏",
    "同义改写没反应",
    "被干扰项带偏",
    "中途走神",
    "暂不确定",
]
MAX_RESTORE_RETRIES = 3
SEEKABLE_STATUSES = (
    QMediaPlayer.MediaStatus.LoadedMedia,
    QMediaPlayer.MediaStatus.StalledMedia,
    QMediaPlayer.MediaStatus.BufferingMedia,
    QMediaPlayer.MediaStatus.BufferedMedia,
    QMediaPlayer.MediaStatus.EndOfMedia,
)
READY_STATUSES = (
    QMediaPlayer.MediaStatus.LoadedMedia,
    QMediaPlayer.MediaStatus.BufferedMedia,
)


def _restore_reached(value: int, target: int) -> bool:
    return value == target or (value > 0 and abs(value - target) <= min(250, max(0, target // 2)))


def _mark_phrases(text: str, phrases: list[str]) -> str:
    escaped = html.escape(text)
    for phrase in sorted({p for p in phrases if p}, key=len, reverse=True):
        pattern = re.escape(html.escape(phrase))
        escaped = re.sub(
            pattern,
            r'<span style="background:#FFE7A3; text-decoration:underline;">\g<0></span>',
            escaped,
            count=1,
            flags=re.IGNORECASE,
        )
    return escaped


class QuestionBlock(QFrame):
    def __init__(self, index: int, question: dict, on_select, disabled: bool = False):
        super().__init__()
        self.setObjectName("card")
        self.index = index
        self.question = question
        self.choices: list[QLabel] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
        self.body = layout
        head = QHBoxLayout()
        head.addWidget(pill(f"第 {index + 1} 题", "soft"))
        self.hint_badge = pill("提示", "warn")
        self.hint_badge.hide()
        head.addWidget(self.hint_badge)
        head.addStretch(1)
        layout.addLayout(head)
        prompt = label(question["prompt"])
        prompt.setStyleSheet("font-weight:600;")
        layout.addWidget(prompt)
        self.hint_line = QLabel("")
        self.hint_line.setWordWrap(True)
        self.hint_line.setTextFormat(Qt.TextFormat.RichText)
        self.hint_line.setStyleSheet("color:#8A4F1C; font-size:12px;")
        self.hint_line.hide()
        layout.addWidget(self.hint_line)
        self.group = QButtonGroup(self)
        for choice_index, choice in enumerate(question["choices"]):
            row = QHBoxLayout()
            radio = QRadioButton(chr(65 + choice_index))
            radio.setAccessibleName(f"{index + 1} {chr(65 + choice_index)} {choice}")
            radio.setEnabled(not disabled)
            radio.toggled.connect(
                lambda checked, i=choice_index: on_select(index, i) if checked else None
            )
            self.group.addButton(radio, choice_index)
            row.addWidget(radio)
            choice_label = label(choice)
            choice_label.setTextFormat(Qt.TextFormat.RichText)
            self.choices.append(choice_label)
            row.addWidget(choice_label, 1)
            layout.addLayout(row)

    def set_answer(self, value: int | None) -> None:
        if value is not None and 0 <= value < len(self.question["choices"]):
            self.group.button(value).setChecked(True)

    def answer(self) -> int:
        return self.group.checkedId()

    def set_hints(self, hints: list[dict]) -> None:
        active = bool(hints)
        self.hint_badge.setVisible(active)
        if active:
            parts = []
            keywords = [hint.get("cue") or hint["text"] for hint in hints if hint["kind"] == "keyword"]
            synonyms = [hint.get("cue") or hint["text"] for hint in hints if hint["kind"] == "synonym"]
            if keywords:
                parts.append("<b>原词</b> " + "、".join(html.escape(item) for item in keywords))
            if synonyms:
                parts.append("<b>同义</b> " + "、".join(html.escape(item) for item in synonyms))
            self.hint_line.setText("　｜　".join(parts))
            self.hint_line.show()
        else:
            self.hint_line.clear()
            self.hint_line.hide()
        for index, choice in enumerate(self.question["choices"]):
            phrases = [hint["text"] for hint in hints if hint.get("choice") == index]
            self.choices[index].setText(_mark_phrases(choice, phrases) if phrases else html.escape(choice))

    def add_cause_combo(self, current: str, on_change) -> None:
        row = QHBoxLayout()
        row.addWidget(QLabel("错因"))
        combo = QComboBox()
        combo.addItems(CAUSES)
        if current in CAUSES:
            combo.setCurrentText(current)
        combo.currentTextChanged.connect(on_change)
        row.addWidget(combo, 1)
        self.body.addLayout(row)


class ListeningPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.session: PracticeSession | None = None
        self.material: dict | None = None
        self.mode = "assisted"
        self.review_mode = False
        self.result = None
        self.blocks: list[QuestionBlock] = []
        self._list_actions: dict[str, QPushButton] = {}
        self.audio_error = False
        self.player: QMediaPlayer | None = None
        self.output: QAudioOutput | None = None
        self._duration = 0
        self._review_rendered_duration: int | None = None
        self._review_focus_ordinal: int | None = None
        self._expected_source = QUrl()
        self._pending_position = 0
        self._restore_target: int | None = None
        self._restore_retries = 0
        self._last_position = 0
        self._awaiting_fresh_start = False
        self._active_key: tuple | None = None
        self._bookmarks: list[int] = []
        self.stack = QStackedWidget(self)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.stack)
        self.list_page = QWidget()
        self.list_layout = QVBoxLayout(self.list_page)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(10)
        self.session_page = QWidget()
        self.session_layout = QVBoxLayout(self.session_page)
        self.session_layout.setContentsMargins(0, 0, 0, 0)
        self.session_layout.setSpacing(8)
        self.stack.addWidget(self.list_page)
        self.stack.addWidget(self.session_page)
        self._build_list()
        self._build_session()
        self._save_timer = QTimer(self)
        self._save_timer.setInterval(3000)
        self._save_timer.timeout.connect(self._save)
        self._review_focus_timer = QTimer(self)
        self._review_focus_timer.setSingleShot(True)
        self._review_focus_timer.timeout.connect(self._scroll_to_review_question)

    def _ensure_player(self) -> None:
        """Create the media stack only when a listening pack is opened.

        Constructing QAudioOutput can block on machines without an audio
        session, so it must not run during application startup.
        """
        if self.player is not None:
            return
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.output.setVolume(0.65)
        self.player.positionChanged.connect(self._position_changed)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.playbackStateChanged.connect(self._state_changed)
        self.player.errorOccurred.connect(self._audio_error)
        self.player.mediaStatusChanged.connect(self._media_status)
        self.player.seekableChanged.connect(self._seekable_changed)

    # ------------------------------------------------------------------- list
    def _build_list(self) -> None:
        head = QHBoxLayout()
        title = label("听力精练", "pageTitle")
        title.setStyleSheet("font-size:17px;")
        head.addWidget(title)
        head.addStretch(1)
        self.list_level = label("", "muted")
        head.addWidget(self.list_level)
        self.import_button = button("导入听力包", "secondary")
        self.import_button.clicked.connect(self._import)
        head.addWidget(self.import_button)
        self.list_layout.addLayout(head)
        self.list_body = Card()
        self.list_layout.addWidget(self.list_body)
        self.list_layout.addStretch(1)
        hint = label(
            "严格模式：原速、单次播放、不可拖动；助学模式可调速、开启原词与同义提示。",
            "muted",
        )
        self.list_layout.addWidget(hint)

    def _import(self) -> None:
        self.main.import_listening_file()
        self.refresh()

    def refresh(self) -> None:
        self.list_level.setText(self.main.level)
        focused = QApplication.focusWidget()
        keep_focus = focused is not None and self.list_body.isAncestorOf(focused)
        focused_id = next((mid for mid, action in self._list_actions.items() if action is focused), None)
        self._list_actions.clear()
        body = self.list_body.body
        while body.count():
            item = body.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        materials = self.main.db.list_materials("listening", self.main.level)
        if not materials:
            body.addWidget(
                empty_state(
                    "还没有听力材料",
                    "资料库可导入 JSON + 同目录音频；内置示范会在首次启动时注册。",
                    button("去资料库", "primary"),
                )
            )
            if keep_focus:
                self._focus_list_action()
            return
        for row in materials:
            content = self.main.db.material_content(row["id"])
            last = self.main.db.latest_completed_attempt(row["id"])
            unfinished = self.main.db.unfinished_attempt(row["id"])
            card = QFrame()
            card.setObjectName("card")
            row_layout = QHBoxLayout(card)
            row_layout.setContentsMargins(14, 12, 14, 12)
            text = QVBoxLayout()
            title_row = QHBoxLayout()
            title_row.addWidget(label(row["title"]))
            title_row.addWidget(pill(row["level"], "quiet"))
            title_row.addWidget(pill("已见" if self.main.db.exposure_count(row["id"]) else "新材料", "soft"))
            if last:
                title_row.addWidget(pill(f"上次 {int(last['score'] or 0)}/{int(last['total'] or 0)}", "warn"))
            title_row.addStretch(1)
            text.addLayout(title_row)
            segments = content.get("segments", [])
            text.addWidget(
                label(
                    f"{row['source']} · {len(content.get('questions', []))} 题"
                    + (f" · {len(segments)} 句时间轴" if segments else " · 无时间轴，仅普通播放"),
                    "muted",
                )
            )
            row_layout.addLayout(text, 1)
            mode = QComboBox()
            mode.addItems(["助学模式", "严格模式"])
            row_layout.addWidget(mode)
            if unfinished:
                action = button("继续", "primary")
                action.clicked.connect(
                    lambda _=False, mid=row["id"], aid=unfinished["id"], saved_mode=unfinished["mode"]: self.open(
                        mid, attempt_id=aid, mode=saved_mode
                    )
                )
            else:
                action = button("开始", "primary")
                action.clicked.connect(
                    lambda _=False, mid=row["id"], combo=mode: self.open(
                        mid, mode="strict" if combo.currentIndex() == 1 else "assisted"
                    )
                )
            self._list_actions[row["id"]] = action
            row_layout.addWidget(action)
            if last:
                review = button("看上次", "secondary")
                review.clicked.connect(lambda _=False, mid=row["id"], aid=last["id"]: self.open(mid, attempt_id=aid, review=True))
                row_layout.addWidget(review)
            body.addWidget(card)
        if keep_focus:
            self._focus_list_action(focused_id)

    # --------------------------------------------------------------- session
    def _build_session(self) -> None:
        top = QHBoxLayout()
        self.back = button("← 返回列表", "ghost")
        self.back.clicked.connect(self._close)
        top.addWidget(self.back)
        self.title = ElidedLabel("exerciseTitle")
        top.addWidget(self.title, 1)
        self.mode_badge = pill("", "soft")
        top.addWidget(self.mode_badge)
        self.convert = button("转为自由练习", "secondary")
        self.convert.clicked.connect(self._convert_to_free)
        top.addWidget(self.convert)
        self.restart_button = button("重做本题", "secondary")
        self.restart_button.setToolTip("清空当前未交卷草稿并从 00:00 重新开始，保留已完成记录")
        self.restart_button.clicked.connect(self._restart_current)
        top.addWidget(self.restart_button)
        self.session_layout.addLayout(top)

        player_card = Card(padding=12)
        bar = QHBoxLayout()
        self.play_button = button("播放", "primary")
        self.play_button.clicked.connect(self._toggle_play)
        bar.addWidget(self.play_button)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.setSingleStep(5000)
        self.slider.setPageStep(15000)
        self.slider.setAccessibleName("音频进度")
        self.slider.sliderMoved.connect(self._seek)
        self.slider.actionTriggered.connect(self._slider_action)
        bar.addWidget(self.slider, 1)
        self.time_label = label("00:00 / 00:00", "muted", wrap=False)
        self.time_label.setMinimumWidth(105)
        bar.addWidget(self.time_label)
        self.speed = QComboBox()
        for value in ("0.75x", "0.85x", "1.00x", "1.15x", "1.25x"):
            self.speed.addItem(value)
        self.speed.setCurrentText("1.00x")
        self.speed.setAccessibleName("播放速度")
        self.speed.currentTextChanged.connect(self._speed_changed)
        bar.addWidget(self.speed)
        player_card.body.addLayout(bar)
        assist = QHBoxLayout()
        self.orig_hints = QCheckBox("原词提示")
        self.orig_hints.setChecked(True)
        self.orig_hints.toggled.connect(self._hint_options)
        assist.addWidget(self.orig_hints)
        self.syn_hints = QCheckBox("同义转述提示")
        self.syn_hints.setChecked(True)
        self.syn_hints.toggled.connect(self._hint_options)
        assist.addWidget(self.syn_hints)
        self.mark_button = button("这里没听清", "secondary")
        self.mark_button.setToolTip("记录当前播放位置，交卷后可从附近句首复听")
        self.mark_button.clicked.connect(self._mark)
        assist.addWidget(self.mark_button)
        assist.addStretch(1)
        player_card.body.addLayout(assist)
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        player_card.body.addWidget(self.status)
        self.session_layout.addWidget(player_card)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.qscroll = QScrollArea()
        self.qscroll.setWidgetResizable(True)
        self.qscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.qbody = QWidget()
        self.qlayout = QVBoxLayout(self.qbody)
        self.qlayout.setContentsMargins(0, 0, 6, 0)
        self.qlayout.setSpacing(8)
        self.qscroll.setWidget(self.qbody)
        self.splitter.addWidget(self.qscroll)
        self.review = QTextBrowser()
        self.review.setOpenLinks(False)
        self.review.anchorClicked.connect(self._anchor)
        self.review.setAccessibleName("听力原文与复盘")
        self.splitter.addWidget(self.review)
        self.splitter.setSizes([620, 380])
        self.session_layout.addWidget(self.splitter, 1)
        bottom = QHBoxLayout()
        self.now_label = label("", "muted")
        bottom.addWidget(self.now_label, 1)
        self.submit_button = button("交卷并看原文", "primary")
        self.submit_button.clicked.connect(self._submit)
        bottom.addWidget(self.submit_button)
        self.session_layout.addLayout(bottom)

    # ------------------------------------------------------------------- open
    def open(
        self,
        material_id: str,
        attempt_id: str | None = None,
        review: bool = False,
        mode: str = "assisted",
        question_index: int | None = None,
    ) -> None:
        if self.session is not None and not self.review_mode and not self.audio_error:
            self._save()
        try:
            self.material = material_from_db(self.main.db, material_id)
        except KeyError:
            return
        self._review_focus_timer.stop()
        self._review_focus_ordinal = None
        self.mode = mode
        self.review_mode = review
        self.result = None
        self.audio_error = False
        self._active_key = None
        self._bookmarks = []
        self.blocks = []
        self.title.setText(self.material["title"])
        if review:
            self.session = None
            self.result = self.main.db.get_attempt(attempt_id) if attempt_id else self.main.db.latest_completed_attempt(material_id)
        else:
            self.session = PracticeSession(self.main.db, self.material, mode=mode, resume=True, attempt_id=attempt_id)
            if self.session.already_completed:
                self.review_mode = True
                self.result = self.main.db.get_attempt(self.session.attempt_id)
            self.mode = self.session.mode
        if self.review_mode and question_index is not None:
            valid_ordinals = [int(q.get("ordinal", i)) for i, q in enumerate(self.material.get("questions", []))]
            target = int(question_index)
            if target in valid_ordinals:
                self._review_focus_ordinal = target
        self._configure_mode()
        self._build_questions()
        self._load_media()
        self.stack.setCurrentWidget(self.session_page)
        self._save_timer.start()
        if self.review_mode:
            self._show_review_panel()
            if self._review_focus_ordinal is not None:
                self._review_focus_timer.start(0)
        else:
            self.review.setHtml(self._placeholder_html())

    def _configure_mode(self) -> None:
        strict = self.mode == "strict" and not self.review_mode
        self.mode_badge.setText("严格模式" if strict else ("查看上次" if self.review_mode else "助学模式"))
        self.play_button.setEnabled(not self.audio_error)
        self.submit_button.setEnabled(not self.review_mode and not self.audio_error)
        self.speed.setEnabled(not strict)
        self.slider.setEnabled(not strict)
        self.convert.setVisible(strict)
        self.restart_button.setVisible(not self.review_mode and self.session is not None)
        self.orig_hints.setEnabled(not strict)
        self.syn_hints.setEnabled(not strict)
        if strict:
            self.orig_hints.setChecked(False)
            self.syn_hints.setChecked(False)
            self.speed.setCurrentText("1.00x")
            self.status.setText("原速、单次播放，音频结束即锁定；确认后可转为自由练习。")
        else:
            self.status.setText("提示会记入练习记录；严格模式与独立复测不显示提示。")

    def _build_questions(self) -> None:
        while self.qlayout.count():
            item = self.qlayout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        answers = self._answers()
        for index, question in enumerate(self.material.get("questions", [])):
            block = QuestionBlock(index, question, self._select, disabled=self.review_mode)
            block.set_answer(answers.get(index))
            self.blocks.append(block)
            if self.review_mode and self.result is not None:
                stored = {
                    int(row["ordinal"]): dict(row)
                    for row in self.main.db.attempt_answers(self.result["id"])
                }.get(index, {})
                if stored and not stored.get("correct") and stored.get("choice") is not None:
                    defect = stored.get("error_cause", "")
                    block.add_cause_combo(
                        defect,
                        lambda text, aid=self.result["id"], qid=question["id"]: self.main.db.set_error_cause(
                            aid, qid, text
                        ),
                    )
            self.qlayout.addWidget(block)
        self.qlayout.addStretch(1)
        self.submit_button.setVisible(not self.review_mode)

    def _answers(self) -> dict[int, int]:
        if self.session is not None:
            return self.session.answers
        if self.result is not None:
            return {
                int(row["ordinal"]): row["choice"]
                for row in self.main.db.attempt_answers(self.result["id"])
                if row["choice"] is not None
            }
        return {}

    def _cancel_pending_restore(self) -> None:
        self._pending_position = 0
        self._restore_target = None
        self._restore_retries = 0

    def _known_media_duration(self) -> int:
        if (
            self.player is None
            or self.audio_error
            or self._expected_source.isEmpty()
            or self.player.source() != self._expected_source
        ):
            return 0
        dur = int(self.player.duration() or 0)
        return dur if dur > 0 else 0

    def _is_seek_target_valid(self, ms: int) -> bool:
        duration = self._known_media_duration()
        return duration > 0 and 0 <= int(ms) < duration

    def _can_seek_media(self) -> bool:
        return (
            self.player is not None
            and not self.audio_error
            and not self._expected_source.isEmpty()
            and self.player.source() == self._expected_source
            and self.player.mediaStatus() in SEEKABLE_STATUSES
            and self.player.isSeekable()
            and self.player.duration() > 0
        )

    def _is_media_ready(self) -> bool:
        return (
            self._can_seek_media()
            and self.player is not None
            and self.player.mediaStatus() in READY_STATUSES
        )

    def _effective_position(self) -> int:
        if self._restore_target is not None:
            return max(0, int(self._restore_target))
        if self._pending_position:
            return max(0, int(self._pending_position))
        if not self._can_seek_media() or self.player is None:
            return max(0, int(self._last_position))
        pos = max(0, int(self.player.position()))
        if pos == 0 and self._last_position and not self.player.isPlaying():
            return max(0, int(self._last_position))
        return pos

    def _apply_pending_position(self) -> None:
        if not self._pending_position or not self._is_media_ready() or self.player is None:
            return
        limit = int(self.player.duration())
        if limit <= 0:
            return
        self._duration = limit
        if self.slider.maximum() != limit:
            self.slider.setRange(0, limit)
        pos = min(self._pending_position, limit)
        cur = max(0, min(int(self.player.position()), limit))
        if self._restore_target == pos:
            if _restore_reached(cur, pos):
                self._commit_restored_position(cur)
            return
        if self._restore_retries >= MAX_RESTORE_RETRIES:
            return
        self._restore_target = pos
        self._restore_retries += 1
        self.slider.setValue(pos)
        self.player.setPosition(pos)
        if self._restore_target == pos:
            cur = max(0, min(int(self.player.position()), limit))
            if _restore_reached(cur, pos):
                self._commit_restored_position(cur)

    def _commit_restored_position(self, pos: int) -> None:
        self._cancel_pending_restore()
        self._awaiting_fresh_start = False
        self._last_position = pos
        if not self.slider.isSliderDown():
            self.slider.setValue(pos)
        if self.session is not None:
            self.session.set_position(pos)
        self.play_button.setText("继续" if pos else "播放")
        self._update_time()
        self._update_hints(pos)
        self._update_now(pos)

    def _load_media(self) -> None:
        self.now_label.clear()
        audio_path = self.material.get("audio_path", "")
        self._ensure_player()
        self._cancel_pending_restore()
        self._expected_source = QUrl()
        self.player.stop()
        if not self.player.source().isEmpty():
            self.player.setSource(QUrl())
        self._duration = int(self.material.get("duration_ms", 0) or 0)
        self.slider.setRange(0, 0)
        self.slider.setValue(0)
        position = max(0, int(self.session.position_ms)) if self.session else 0
        self._pending_position = position
        self._last_position = position
        self._awaiting_fresh_start = position == 0
        self.play_button.setEnabled(True)
        self.submit_button.setEnabled(not self.review_mode)
        self.play_button.setText("继续" if position else "播放")
        if not audio_path:
            self.audio_error = True
            self._cancel_pending_restore()
            self.play_button.setEnabled(False)
            self.submit_button.setEnabled(False)
            self.status.setText("音频缺失或恢复时未唯一匹配，无法播放。请重新导入该听力包；已保存的答案不会丢失。")
            self._update_time()
            self._update_hints(position)
            return
        self._expected_source = QUrl.fromLocalFile(audio_path)
        self.player.setSource(self._expected_source)
        self._apply_pending_position()
        self._update_time()
        self._update_hints(position)

    # ---------------------------------------------------------------- player
    def _toggle_play(self) -> None:
        if self.audio_error or not self.material or self.player is None:
            return
        if self.player.isPlaying():
            self.player.pause()
            self._save()
        else:
            self._awaiting_fresh_start = False
            self.player.play()

    def _state_changed(self, _state) -> None:
        if self.player is None or self.player.source() != self._expected_source:
            return
        if self.player.isPlaying():
            self._awaiting_fresh_start = False
        pos = self._effective_position()
        self.play_button.setText("暂停" if self.player.isPlaying() else "继续" if pos else "播放")
        if (
            not self.player.isPlaying()
            and not self._pending_position
            and self._restore_target is None
            and not self._awaiting_fresh_start
        ):
            self._save()

    def _media_status(self, status) -> None:
        if self.player is None or self.player.source() != self._expected_source:
            return
        if status in READY_STATUSES:
            dur = self._known_media_duration()
            if dur > 0:
                self._duration = dur
                self.slider.setRange(0, dur)
                self._update_time()
                if self.review_mode and self.result is not None and dur != self._review_rendered_duration:
                    self._show_review_panel()
            self._apply_pending_position()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.play_button.setText("已播完")
            if self.mode == "strict" and not self.review_mode:
                self.play_button.setEnabled(False)
                self.status.setText("严格模式音频已结束；可以交卷。")

    def _seekable_changed(self, seekable: bool) -> None:
        if seekable and self.player is not None and self.player.source() == self._expected_source:
            self._apply_pending_position()

    def _audio_error(self, *_args) -> None:
        if self.player is None or self._expected_source.isEmpty() or self.player.source() != self._expected_source:
            return
        if (
            self.player.error() == QMediaPlayer.Error.NoError
            and self.player.mediaStatus() != QMediaPlayer.MediaStatus.InvalidMedia
        ):
            return
        self.audio_error = True
        self._cancel_pending_restore()
        self.slider.setRange(0, 0)
        self.slider.setValue(0)
        self.play_button.setEnabled(False)
        self.submit_button.setEnabled(False)
        self.status.setText("音频无法解码。请检查文件或换一份材料；已保存的答案不会丢失。")

    def _duration_changed(self, _value: int) -> None:
        if self.player is None or self._expected_source.isEmpty() or self.player.source() != self._expected_source:
            return
        dur = self._known_media_duration()
        if dur > 0:
            self._duration = dur
            self.slider.setRange(0, dur)
        else:
            self.slider.setRange(0, 0)
        self._apply_pending_position()
        self._update_time()
        if self.review_mode and self.result is not None and dur != self._review_rendered_duration:
            self._show_review_panel()

    def _position_changed(self, value: int) -> None:
        if self.material is None or self.player is None or self.player.source() != self._expected_source:
            return
        limit = self.slider.maximum() or max(0, int(self.player.duration()))
        pos = max(0, min(int(value), limit)) if limit else max(0, int(value))
        if self._restore_target is not None:
            if _restore_reached(pos, self._restore_target):
                self._commit_restored_position(pos)
            elif self._restore_retries < MAX_RESTORE_RETRIES and self._is_media_ready():
                self._restore_retries += 1
                self.player.setPosition(self._restore_target)
            return
        if self._pending_position:
            return
        if self._awaiting_fresh_start and not self.player.isPlaying() and pos > 0:
            return
        if pos == 0 and self._last_position and not self.player.isPlaying():
            return
        self._last_position = pos
        if not self.slider.isSliderDown():
            self.slider.setValue(pos)
        if self.session is not None:
            self.session.set_position(pos)
        self._update_time()
        self._update_hints(pos)
        self._update_now(pos)

    def _slider_action(self, action: int) -> None:
        kind = QAbstractSlider.SliderAction(action)
        # A drag already goes through sliderMoved; setValue does not emit actionTriggered.
        if kind in (QAbstractSlider.SliderAction.SliderMove, QAbstractSlider.SliderAction.SliderNoAction):
            return
        if (self.mode == "strict" and not self.review_mode) or not self._can_seek_media():
            self.slider.setSliderPosition(self.slider.value())
            return
        self._seek(self.slider.sliderPosition())

    def _seek(self, value: int) -> None:
        if self.mode == "strict" and not self.review_mode:
            return
        if not self._can_seek_media() or self.player is None:
            return
        pos = max(0, min(int(value), int(self.player.duration())))
        self._cancel_pending_restore()
        self._last_position = pos
        self.player.setPosition(pos)
        self.slider.setValue(pos)
        if self.session is not None:
            self.session.set_position(pos)
            self.session.mark_event("seek", {"ms": pos})
            self.session.save()
        self._update_time()
        self._update_hints(pos)
        self._update_now(pos)

    def _speed_changed(self, text: str) -> None:
        try:
            rate = float(text.replace("x", ""))
        except ValueError:
            rate = 1.0
        if self.player is not None:
            self.player.setPlaybackRate(rate)
        if self.session is not None:
            self.session.assistance["speed"] = rate
            self.session.mark_event("speed", {"rate": rate})
        self._update_hints(self._effective_position())

    def _update_time(self) -> None:
        def fmt(ms: int) -> str:
            seconds = max(0, ms // 1000)
            return f"{seconds // 60:02d}:{seconds % 60:02d}"

        position = self._effective_position()
        self.time_label.setText(f"{fmt(position)} / {fmt(self._duration)}")

    def _update_now(self, value: int) -> None:
        segment = self._segment_at(value)
        if segment:
            text = segment["text"]
            self.now_label.setText(f"当前：{text[:70]}{'…' if len(text) > 70 else ''}")
        else:
            self.now_label.setText("")

    def _segment_at(self, value: int) -> dict | None:
        for segment in self.material.get("segments", []):
            if segment["start_ms"] <= value < segment["end_ms"]:
                return segment
        return None

    # ------------------------------------------------------------------- hints
    def _update_hints(self, value: int) -> None:
        if not self.material or self.review_mode:
            return
        enabled = []
        if self.orig_hints.isChecked():
            enabled.append("keyword")
        if self.syn_hints.isChecked():
            enabled.append("synonym")
        active: list[dict] = []
        for question in self.material.get("questions", []):
            hints = []
            for hint in question.get("hints", []):
                if hint.get("kind") not in enabled:
                    continue
                if hint.get("start_ms") is None or hint.get("end_ms") is None:
                    continue
                if hint["start_ms"] <= value < hint["end_ms"]:
                    hints.append(hint)
            active.append({"index": question.get("ordinal", 0), "hints": hints})
        key = tuple(
            (item["index"], tuple(sorted((h["choice"], h["text"], h["kind"]) for h in item["hints"])))
            for item in active
        )
        if key == self._active_key:
            return
        self._active_key = key
        for item in active:
            if 0 <= item["index"] < len(self.blocks):
                self.blocks[item["index"]].set_hints(item["hints"])
                if item["hints"] and self.session is not None:
                    self.session.mark_event("hint", {"q": item["index"], "texts": [h["text"] for h in item["hints"]]})

    def _hint_options(self) -> None:
        self._active_key = None
        self._update_hints(self.player.position() if self.player else 0)
        if self.session is not None:
            self.session.assistance.update(
                {
                    "original_hints": self.orig_hints.isChecked(),
                    "synonym_hints": self.syn_hints.isChecked(),
                }
            )

    def _convert_to_free(self) -> None:
        answer = QMessageBox.question(
            self,
            "转为自由练习",
            "转换后会记录本次使用了提示或调速，不能再回到严格模式。继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.mode = "assisted"
        if self.session is not None:
            self.session.assistance["converted_from_strict"] = True
        self._configure_mode()

    def _confirm_restart(self) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("重做当前听力")
        mode_hint = "严格模式将保持不变。" if self.mode == "strict" else "当前模式将保持不变。"
        box.setText("确定清空当前未交卷的作答与播放进度，从 00:00 重新开始吗？")
        box.setInformativeText(f"{mode_hint}已交卷的历史记录、错题和其他题组草稿都会保留。")
        confirm_btn = box.addButton("重做本题", QMessageBox.ButtonRole.AcceptRole)
        cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel_btn)
        box.setEscapeButton(cancel_btn)
        box.exec()
        return box.clickedButton() is confirm_btn

    def _restart_current(self) -> None:
        if self.session is None or self.material is None or self.review_mode:
            return
        was_timer_active = self._save_timer.isActive()
        self._save_timer.stop()
        if not self._confirm_restart():
            if was_timer_active:
                self._save_timer.start()
            return
        try:
            fresh = self.session.restart()
        except (sqlite3.Error, ValueError) as exc:
            if was_timer_active:
                self._save_timer.start()
            QMessageBox.warning(
                self,
                "重做失败",
                f"无法重置当前未交卷草稿，已保留原有作答与进度。\n\n原因：{exc}",
            )
            return
        self.session = fresh
        self.mode = fresh.mode
        self.result = None
        self.review_mode = False
        self.audio_error = False
        self._active_key = None
        self._bookmarks = []
        self.blocks = []
        self.speed.blockSignals(True)
        self.speed.setCurrentText("1.00x")
        self.speed.blockSignals(False)
        if self.player is not None:
            self.player.setPlaybackRate(1.0)
        self._configure_mode()
        self._build_questions()
        self._load_media()
        self.now_label.setText("")
        self.review.setHtml(self._placeholder_html())
        self._save_timer.start()

    # ------------------------------------------------------------------ answer
    def _select(self, index: int, choice: int) -> None:
        if self.session is None or self.review_mode:
            return
        self.session.select(index, choice)
        self.session.save()
        self.status.setText(f"已答 {self.session.answered_count()} / {len(self.blocks)}")

    def _mark(self) -> None:
        if self.session is None or self.review_mode or self.player is None:
            return
        ms = int(self.player.position())
        self._bookmarks.append(ms)
        self.session.mark_event("bookmark", {"ms": ms})
        self.status.setText(f"已记录断点 {len(self._bookmarks)} 个，交卷后可回听。")

    def _submit(self) -> None:
        if self.session is None or self.audio_error:
            return
        unanswered = self.session.unanswered()
        if unanswered:
            answer = QMessageBox.question(
                self,
                "还有未答题目",
                f"第 {', '.join(map(str, unanswered))} 题未作答，空白计为错误。仍要交卷吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.session.save()
        result = self.session.submit()
        self._cancel_pending_restore()
        if self.player is not None:
            self.player.pause()
        self.review_mode = True
        self.result = self.main.db.get_attempt(self.session.attempt_id)
        self.mode_badge.setText(f"已交卷 · {int(result.score)}/{result.total}")
        self.submit_button.setVisible(False)
        self.restart_button.setVisible(False)
        for block in self.blocks:
            for button_ in block.group.buttons():
                button_.setEnabled(False)
        self._show_review_panel()

    # ----------------------------------------------------------------- review
    def _show_review_panel(self) -> None:
        if self.result is None:
            return
        answers = {
            int(row["ordinal"]): dict(row) for row in self.main.db.attempt_answers(self.result["id"])
        }
        parts = [
            f"<div style='font-size:17px;font-weight:700;margin-bottom:6px;'>成绩 "
            f"{int(self.result['score'] or 0)}/{int(self.result['total'] or 0)}"
            f"<span style='font-size:12px;color:#5D7167;font-weight:400;'> · 练习成绩，非官方分数</span></div>"
        ]
        actual_dur = self._known_media_duration()
        self._review_rendered_duration = actual_dur

        def _fmt_ms(ms: int) -> str:
            safe = max(0, int(ms))
            return f"{safe // 60000:02d}:{safe % 60000 // 1000:02d}"

        if self._bookmarks:
            bm_items = []
            for ms in self._bookmarks:
                if actual_dur > 0 and 0 <= ms < actual_dur:
                    bm_items.append(f"<a href='seek:{ms}'>{_fmt_ms(ms)}</a>")
                elif actual_dur > 0:
                    bm_items.append(f"<span>{_fmt_ms(ms)}（超出时长）</span>")
                else:
                    bm_items.append(f"<span>{_fmt_ms(ms)}</span>")
            parts.append("<div style='color:#8A4F1C;'>断点：" + "、".join(bm_items) + "</div>")
        for question in self.material.get("questions", []):
            index = question["ordinal"]
            answer = answers.get(index, {})
            choice = answer.get("choice")
            correct = choice == question["correct"]
            mark = "答对" if correct else ("未作答" if choice is None else "答错")
            color = "#1D5B49" if correct else "#A33B32"
            focused = self._review_focus_ordinal == index
            box_style = (
                "margin-top:12px;background:#FFF0C2;border-left:4px solid #C99A2E;padding:6px 8px;"
                if focused
                else "margin-top:12px;"
            )
            parts.append(
                f"<div style='{box_style}'><a name='question-{index}' style='text-decoration:none;'>"
                f"<b style='color:{color};'>第 {index + 1} 题 · {mark}</b></a>"
                f"<div style='color:#5D7167;font-size:12px;'>正确选项 {chr(65 + question['correct'])}</div></div>"
            )
            if question.get("explanation"):
                parts.append(f"<div style='margin:4px 0 6px 0;'>{html.escape(question['explanation'])}</div>")
            for evidence in question.get("evidence", []):
                start_ms = evidence.get("start_ms")
                if start_ms is not None:
                    if actual_dur > 0 and 0 <= int(start_ms) < actual_dur:
                        parts.append(
                            f"<div><a href='seek:{int(start_ms)}'>回听证据 {_fmt_ms(int(start_ms))}</a></div>"
                        )
                    elif actual_dur > 0:
                        parts.append(
                            f"<div style='color:#8A4F1C;'>证据时间 {_fmt_ms(int(start_ms))} 超出音频时长，无法定位</div>"
                        )
                    else:
                        parts.append(
                            f"<div style='color:#5D7167;'>证据时间 {_fmt_ms(int(start_ms))}（音频时长未知）</div>"
                        )
            if not correct:
                cause = answer.get("error_cause", "")
                options = "".join(
                    f"<option value=\"{html.escape(c)}\" {'selected' if cause == c else ''}>{html.escape(c)}</option>"
                    for c in CAUSES
                )
                parts.append(
                    f"<div style='margin-top:4px;'>错因：<select id='cause-{index}'>{options}</select></div>"
                )
        if self.material.get("segments"):
            header = "听力原文 · 点击句首复听" if actual_dur > 0 else "听力原文"
            parts.append(f"<div style='margin-top:18px;font-size:16px;font-weight:700;'>{header}</div>")
            for segment in self.material["segments"]:
                seg_ms = int(segment["start_ms"])
                if actual_dur > 0 and 0 <= seg_ms < actual_dur:
                    prefix = (
                        f"<a href='seek:{seg_ms}' style='color:#5D7167;text-decoration:none;'>"
                        f"[{_fmt_ms(seg_ms)}]</a>"
                    )
                else:
                    prefix = f"<span style='color:#5D7167;'>[{_fmt_ms(seg_ms)}]</span>"
                parts.append(
                    f"<p style='margin:0 0 8px 0;line-height:1.6;'>{prefix} "
                    f"{html.escape(segment['text'])}</p>"
                )
        elif self.material.get("transcript"):
            parts.append("<div style='margin-top:18px;font-size:16px;font-weight:700;'>听力原文</div>")
            parts.append(f"<p style='line-height:1.7;'>{html.escape(self.material['transcript'])}</p>")
        self.review.setHtml("".join(parts))
        if self._review_focus_ordinal is not None:
            self.review.scrollToAnchor(f"question-{self._review_focus_ordinal}")
        else:
            self.review.verticalScrollBar().setValue(0)

    def _scroll_to_review_question(self) -> None:
        if not self.review_mode or self._review_focus_ordinal is None:
            return
        target = next(
            (b for b in self.blocks if int(b.question.get("ordinal", b.index)) == self._review_focus_ordinal),
            None,
        )
        if target is not None:
            self.qlayout.activate()
            self.qbody.adjustSize()
            self.qscroll.ensureWidgetVisible(target, 24, 24)
        self.review.scrollToAnchor(f"question-{self._review_focus_ordinal}")

    def _anchor(self, url: QUrl) -> None:
        text = url.toString()
        if not text.startswith("seek:"):
            return
        try:
            target_ms = int(text[5:])
        except ValueError:
            return
        actual_dur = self._known_media_duration()
        if actual_dur <= 0 or not self._can_seek_media() or self.player is None:
            self.status.setText("当前音频时长未知或暂不可定位，无法跳转。")
            return
        if not self._is_seek_target_valid(target_ms):
            self.status.setText(
                f"回听位置 {target_ms // 60000:02d}:{target_ms % 60000 // 1000:02d} 超出音频时长，已忽略。"
            )
            return
        self._cancel_pending_restore()
        self._last_position = target_ms
        self.player.setPosition(target_ms)
        self.slider.setValue(target_ms)
        self.player.play()

    def _placeholder_html(self) -> str:
        lines = [
            "<div style='font-size:16px;font-weight:700;'>交卷后显示原文与逐题复盘</div>",
            "<div style='color:#5D7167;margin-top:8px;'>当前可用：独立作答、播放控制、断点标记。</div>",
        ]
        if self.material.get("segments"):
            lines.append("<div style='color:#5D7167;margin-top:8px;'>材料含逐句时间轴，助学模式下会在题面标出原词与同义转述。</div>")
        else:
            lines.append("<div style='color:#8A4F1C;margin-top:8px;'>材料无时间轴：只提供普通播放，不显示同步高亮。</div>")
        return "".join(lines)

    def _save(self) -> None:
        if self.session is None or self.review_mode or self.audio_error:
            return
        self.session.set_position(self._effective_position())
        self.session.save()

    def reset_session(self) -> None:
        self._save_timer.stop()
        self._review_focus_timer.stop()
        self._review_rendered_duration = None
        self._review_focus_ordinal = None
        self._expected_source = QUrl()
        self._cancel_pending_restore()
        self._last_position = 0
        self._awaiting_fresh_start = False
        self.audio_error = False
        if self.player is not None:
            self.player.stop()
            if not self.player.source().isEmpty():
                self.player.setSource(QUrl())
        self.session = None
        self.material = None
        self.title.setText("")
        self.result = None
        self.review_mode = False
        self.stack.setCurrentWidget(self.list_page)

    def _focus_list_action(self, material_id: str | None = None) -> None:
        if not self.isVisible() or self.stack.currentWidget() is not self.list_page:
            return
        target = self._list_actions.get(material_id) if material_id is not None else None
        if target is None:
            target = next(iter(self._list_actions.values()), self.import_button)
        if target.isEnabled():
            target.setFocus(Qt.FocusReason.OtherFocusReason)

    def _close(self) -> None:
        material_id = self.material["id"] if self.material is not None else None
        self._save()
        self.reset_session()
        self.refresh()
        self._focus_list_action(material_id)
