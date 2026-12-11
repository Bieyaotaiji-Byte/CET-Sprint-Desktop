"""Reading panel: passage on the left, current question and explanation on the right."""
from __future__ import annotations

import html
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QRadioButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..content import material_from_db
from ..session import PracticeSession
from ..stats import KIND_LABELS
from .components import Card, ElidedLabel, PageHeader, button, empty_state, label, pill


class ReadingPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.session: PracticeSession | None = None
        self.material: dict | None = None
        self.review_mode = False
        self.result = None
        self.current_index = 0
        self._return_scroll = 0
        self._highlight = ""
        self._narrow = False
        self._single_pref = False
        self._show_passage = False
        self.stack = QStackedWidget(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)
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
        self._build_list_header()
        self._build_session()

    # ------------------------------------------------------------------- list
    def _build_list_header(self) -> None:
        head = QHBoxLayout()
        title = label("阅读精读", "pageTitle")
        title.setStyleSheet("font-size:17px;")
        head.addWidget(title)
        head.addStretch(1)
        self.level_label = label("", "muted")
        head.addWidget(self.level_label)
        self.list_layout.addLayout(head)
        self.list_body = Card()
        self.list_layout.addWidget(self.list_body)
        self.list_layout.addStretch(1)

    def refresh(self) -> None:
        self.level_label.setText(self.main.level)
        body = self.list_body.body
        while body.count():
            item = body.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        materials = self.main.db.list_materials("reading", self.main.level)
        if not materials:
            body.addWidget(
                empty_state(
                    "还没有阅读材料",
                    "资料库可导入包含段落与题目的 JSON 阅读包；内置示范会在首次启动时注册。",
                    button("去资料库", "primary"),
                )
            )
            return
        for row in materials:
            content = self.main.db.material_content(row["id"])
            questions = content.get("questions", [])
            paragraphs = content.get("paragraphs", [])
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
            title_row.addWidget(pill(f"{len(paragraphs)} 段 · {len(questions)} 题", "soft"))
            if last:
                title_row.addWidget(pill(f"上次 {int(last['score'] or 0)}/{int(last['total'] or 0)}", "warn"))
            title_row.addStretch(1)
            text.addLayout(title_row)
            text.addWidget(label(f"{row['source']} · {row['license']}", "muted"))
            row_layout.addLayout(text, 1)
            if unfinished:
                action = button("继续", "primary")
                action.clicked.connect(lambda _=False, mid=row["id"], aid=unfinished["id"]: self.open(mid, attempt_id=aid))
            else:
                action = button("开始练习", "primary")
                action.clicked.connect(lambda _=False, mid=row["id"]: self.open(mid))
            row_layout.addWidget(action)
            if last:
                review = button("看上次", "secondary")
                review.clicked.connect(lambda _=False, mid=row["id"], aid=last["id"]: self.open(mid, attempt_id=aid, review=True))
                row_layout.addWidget(review)
            body.addWidget(card)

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
        self.single_toggle = button("单栏模式", "secondary")
        self.single_toggle.setCheckable(True)
        self.single_toggle.toggled.connect(self._toggle_single)
        top.addWidget(self.single_toggle)
        self.pane_toggle = button("显示原文", "ghost")
        self.pane_toggle.clicked.connect(self._toggle_pane)
        self.pane_toggle.hide()
        top.addWidget(self.pane_toggle)
        self.session_layout.addLayout(top)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.passage = QTextBrowser()
        self.passage.setOpenExternalLinks(False)
        self.passage.setAccessibleName("阅读原文")
        self.splitter.addWidget(self.passage)
        right = QWidget()
        self.right_layout = QVBoxLayout(right)
        self.right_layout.setContentsMargins(12, 0, 0, 0)
        self.right_layout.setSpacing(8)
        self.qscroll = QScrollArea()
        self.qscroll.setWidgetResizable(True)
        self.qscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.qbody = QWidget()
        self.qlayout = QVBoxLayout(self.qbody)
        self.qlayout.setContentsMargins(0, 0, 0, 0)
        self.qlayout.setSpacing(8)
        self.qscroll.setWidget(self.qbody)
        self.right_layout.addWidget(self.qscroll, 1)
        self.right_layout.addWidget(self._build_nav())
        self.splitter.addWidget(right)
        self.splitter.setSizes([550, 450])
        self.splitter.splitterMoved.connect(lambda *_: self._save_progress())
        self.session_layout.addWidget(self.splitter, 1)
        self.return_button = button("返回刚才位置", "ghost")
        self.return_button.clicked.connect(self._return_to_scroll)
        self.return_button.hide()
        self.session_layout.addWidget(self.return_button, 0, Qt.AlignmentFlag.AlignLeft)
        self._save_timer = QTimer(self)
        self._save_timer.setInterval(4000)
        self._save_timer.timeout.connect(self._save_progress)
        self._save_timer.start()
        self._pending_scroll_value = 0
        self._scroll_restore_timer = QTimer(self)
        self._scroll_restore_timer.setSingleShot(True)
        self._scroll_restore_timer.timeout.connect(self._apply_pending_scroll)

    def _build_nav(self) -> QWidget:
        nav = QWidget()
        row = QHBoxLayout(nav)
        row.setContentsMargins(0, 0, 0, 0)
        self.prev = button("上一题", "secondary")
        self.prev.clicked.connect(lambda: self._go(-1))
        self.next = button("下一题", "secondary")
        self.next.clicked.connect(lambda: self._go(1))
        self.counter = label("", "muted", wrap=False)
        self.submit_button = button("交卷并看详解", "primary")
        self.submit_button.clicked.connect(self._submit)
        row.addWidget(self.prev)
        row.addWidget(self.next)
        row.addWidget(self.counter, 1, Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.submit_button)
        return nav

    # ------------------------------------------------------------------- open
    def open(
        self,
        material_id: str,
        attempt_id: str | None = None,
        review: bool = False,
        mode: str = "assisted",
        question_index: int | None = None,
    ) -> None:
        try:
            self.material = material_from_db(self.main.db, material_id)
        except KeyError:
            return
        if self.material.get("material_type") != "reading":
            return
        self.title.setText(self.material["title"])
        self.review_mode = review
        self.result = None
        self._highlight = ""
        self.return_button.hide()
        questions = self.material.get("questions", [])
        if review:
            self.session = None
            row = self.main.db.get_attempt(attempt_id) if attempt_id else self.main.db.latest_completed_attempt(material_id)
            self.result = row
            if question_index is not None and questions:
                self.current_index = max(0, min(int(question_index), len(questions) - 1))
            else:
                self.current_index = 0
        else:
            self.session = PracticeSession(self.main.db, self.material, mode=mode, resume=True, attempt_id=attempt_id)
            if self.session.already_completed:
                self.review_mode = True
                self.result = self.main.db.get_attempt(self.session.attempt_id)
                if question_index is not None and questions:
                    self.current_index = max(0, min(int(question_index), len(questions) - 1))
                else:
                    self.current_index = self.session.current_index
            else:
                self.current_index = self.session.current_index
        self.mode_badge.setText("查看上次" if review else ("独立作答" if (self.session and self.session.mode == "strict") else "助学模式"))
        self._render_passage()
        self._render_question()
        self._restore_split()
        self.stack.setCurrentWidget(self.session_page)
        self._save_timer.start()

    def reset_session(self) -> None:
        self._save_timer.stop()
        self._scroll_restore_timer.stop()
        self.session = None
        self.material = None
        self.title.setText("")
        self.result = None
        self.review_mode = False
        self.current_index = 0
        self.stack.setCurrentWidget(self.list_page)

    def _close(self) -> None:
        self._save_progress()
        self.reset_session()
        self.refresh()

    # ---------------------------------------------------------------- passage
    def _render_passage(self) -> None:
        if not self.material:
            return
        parts = []
        for para in self.material.get("paragraphs", []):
            pid = html.escape(para["id"])
            style = "margin:0 0 14px 0; line-height:1.65;"
            if pid == self._highlight:
                style += " background:#FFF0C2; border-left:4px solid #C99A2E; padding:8px 10px;"
            text = html.escape(para["text"]).replace("\n", "<br>")
            parts.append(f'<a name="{pid}"></a><p style="{style}">{text}</p>')
        self.passage.setHtml(
            "<style>p{font-size:16px; color:#22352E;}</style>" + "".join(parts)
        )
        if self._highlight:
            self.passage.scrollToAnchor(self._highlight)

    def _restore_split(self) -> None:
        if not self.material:
            return
        progress = self.main.db.reading_progress(self.material["id"])
        sizes = progress.get("splitter_pos", 550)
        self.splitter.setSizes([sizes, max(250, 1000 - sizes)])
        single = bool(progress.get("single_view", 0))
        self._single_pref = single
        self.single_toggle.blockSignals(True)
        self.single_toggle.setChecked(single)
        self.single_toggle.blockSignals(False)
        self._apply_single(single)
        self._sync_narrow(force=True)
        self._pending_scroll_value = progress.get("scroll_value", 0)
        self._scroll_restore_timer.start(40)
        self.current_index = progress.get("last_question", 0) if self.session is None and not self.review_mode else self.current_index

    def _apply_pending_scroll(self) -> None:
        self.passage.verticalScrollBar().setValue(self._pending_scroll_value)

    def _toggle_single(self, checked: bool) -> None:
        if self._narrow:
            return
        self._single_pref = checked
        self._show_passage = False
        self._apply_single(checked)
        self._save_progress()

    def _toggle_pane(self) -> None:
        self._show_passage = not self._show_passage
        self._apply_single(True)

    def _sync_narrow(self, force: bool = False) -> None:
        if not hasattr(self, "pane_toggle"):
            return
        narrow = self.width() < 780
        if narrow == self._narrow and not force:
            return
        self._narrow = narrow
        self.single_toggle.setEnabled(not narrow)
        if narrow:
            self._show_passage = False
            self._apply_single(True)
        else:
            self._apply_single(self._single_pref)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._sync_narrow()

    def _apply_single(self, single: bool) -> None:
        self.single_toggle.blockSignals(True)
        self.single_toggle.setChecked(single)
        self.single_toggle.blockSignals(False)
        self.single_toggle.setText(
            "窄窗单栏" if single and self._narrow else ("返回分栏" if single else "单栏模式")
        )
        self.pane_toggle.setVisible(single)
        self.pane_toggle.setText("显示题目" if self._show_passage else "显示原文")
        if single:
            self.passage.setVisible(self._show_passage)
            self.qscroll.setVisible(not self._show_passage)
        else:
            self.passage.show()
            self.qscroll.show()

    # --------------------------------------------------------------- question
    def _render_question(self) -> None:
        if not self.material:
            return
        questions = self.material.get("questions", [])
        if not questions:
            return
        self.current_index = max(0, min(self.current_index, len(questions) - 1))
        while self.qlayout.count():
            item = self.qlayout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        q = questions[self.current_index]
        answers = self._answers()
        selected = answers.get(self.current_index)
        card = Card()
        qrow = QHBoxLayout()
        qrow.addWidget(pill(f"第 {self.current_index + 1} / {len(questions)} 题", "soft"))
        self._answered_badge = pill("已作答", "quiet")
        qrow.addWidget(self._answered_badge)
        self._answered_badge.setVisible(selected is not None)
        qrow.addStretch(1)
        type_label = {"careful": "仔细阅读", "matching": "长篇匹配", "cloze": "选词填空"}.get(q.get("type", "careful"), "阅读")
        qrow.addWidget(label(type_label, "muted"))
        card.body.addLayout(qrow)
        prompt = label(q["prompt"])
        prompt.setStyleSheet("font-size:17px; font-weight:600;")
        card.body.addWidget(prompt)
        group = QButtonGroup(self)
        self._group = group
        self._buttons = []
        for index, choice in enumerate(q["choices"]):
            row = QHBoxLayout()
            radio = QRadioButton(chr(65 + index))
            radio.setAccessibleName(f"{self.current_index + 1} {chr(65 + index)} {choice}")
            radio.setChecked(selected == index)
            radio.setEnabled(not self.review_mode)
            radio.toggled.connect(lambda checked, i=index: self._select(i) if checked else None)
            group.addButton(radio, index)
            row.addWidget(radio)
            row.addWidget(label(choice), 1)
            card.body.addLayout(row)
            self._buttons.append(radio)
        self.qlayout.addWidget(card)
        if self.review_mode:
            self._render_explanation(q, selected)
        self.qlayout.addStretch(1)
        self.counter.setText(f"{self.current_index + 1} / {len(questions)}")
        self.prev.setEnabled(self.current_index > 0)
        self.next.setEnabled(self.current_index < len(questions) - 1)
        self.submit_button.setVisible(not self.review_mode)
        self.qscroll.verticalScrollBar().setValue(0)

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

    def _select(self, choice: int) -> None:
        if self.session is None or self.review_mode:
            return
        self.session.select(self.current_index, choice)
        self.session.current_index = self.current_index
        self.session.save()
        self._answered_badge.show()

    def _go(self, delta: int) -> None:
        questions = self.material.get("questions", []) if self.material else []
        if not questions:
            return
        new_index = max(0, min(len(questions) - 1, self.current_index + delta))
        if new_index == self.current_index:
            return
        self.current_index = new_index
        if self.session is not None:
            self.session.current_index = new_index
            self.session.save()
        self._render_question()
        self._save_progress()

    def _render_explanation(self, question: dict, selected: int | None) -> None:
        card = Card()
        correct = question["correct"]
        right = selected == correct
        tone = "答对" if right else ("未作答" if selected is None else "答错")
        head = QHBoxLayout()
        head.addWidget(pill(tone, "soft" if right else "danger"))
        head.addWidget(label(f"正确答案 {chr(65 + correct)}", "muted"))
        head.addStretch(1)
        card.body.addLayout(head)
        card.body.addWidget(label(question.get("explanation") or "本题未提供解析。"))
        for evidence in question.get("evidence", []):
            para = evidence.get("paragraph", "")
            if not para:
                continue
            row = QHBoxLayout()
            row.addWidget(label(f"证据段落：{para}" + (f" · {evidence.get('quote','')[:80]}" if evidence.get("quote") else ""), "muted"), 1)
            locate = button("定位原文", "ghost")
            locate.clicked.connect(lambda _=False, p=para: self._locate(p))
            row.addWidget(locate)
            card.body.addLayout(row)
        self.qlayout.addWidget(card)

    # --------------------------------------------------------------- locating
    def _locate(self, paragraph: str) -> None:
        self._return_scroll = self.passage.verticalScrollBar().value()
        self._highlight = paragraph
        self._render_passage()
        self.return_button.show()

    def _return_to_scroll(self) -> None:
        self.passage.verticalScrollBar().setValue(self._return_scroll)
        self._highlight = ""
        self._render_passage()
        self.return_button.hide()

    # ----------------------------------------------------------------- submit
    def _submit(self) -> None:
        if self.session is None:
            return
        unanswered = self.session.unanswered()
        if unanswered:
            answer = QMessageBox.question(
                self,
                "还有未答题目",
                f"第 {', '.join(map(str, unanswered))} 题未作答，空白将计为错误。仍要交卷吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.session.save()
        result = self.session.submit()
        self.review_mode = True
        self.result = self.main.db.get_attempt(self.session.attempt_id)
        self.mode_badge.setText(f"已交卷 · {int(result.score)}/{result.total}")
        self.submit_button.setVisible(False)
        self._render_question()
        self._save_progress()

    # --------------------------------------------------------------- progress
    def _save_progress(self) -> None:
        if not self.material:
            return
        if self.session is not None and not self.review_mode:
            self.session.current_index = self.current_index
            self.session.save()
        sizes = self.splitter.sizes()
        single = 1 if self._single_pref else 0
        last_question = (
            self.main.db.reading_progress(self.material["id"]).get("last_question", 0)
            if self.review_mode
            else self.current_index
        )
        self.main.db.save_reading_progress(
            self.material["id"],
            last_question,
            sizes[0] if sizes else 550,
            self.passage.verticalScrollBar().value(),
            single,
        )
        self.main.db.set_setting("reading.split", str(sizes[0] if sizes else 550))
