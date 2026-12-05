"""Writing panel: prompt, outline, timer, autosaved draft and rubric self-check."""
from __future__ import annotations

import re
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QStackedWidget,
)

from ..content import material_from_db
from ..session import PracticeSession
from .components import Card, PageHeader, button, clear_layout, empty_state, label, pill, scroll_container


class WritingPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.session: PracticeSession | None = None
        self.material: dict | None = None
        self.mode = "assisted"
        self.review_mode = False
        self.result = None
        self._seconds = 0
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._save_timer = QTimer(self)
        self._save_timer.setInterval(4000)
        self._save_timer.timeout.connect(self._save)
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
        self.session_layout.setSpacing(10)
        self.stack.addWidget(self.list_page)
        self.stack.addWidget(self.session_page)
        self._build_list()
        self._build_session()

    # ------------------------------------------------------------------- list
    def _build_list(self) -> None:
        head = QHBoxLayout()
        title = label("写作训练", "pageTitle")
        title.setStyleSheet("font-size:17px;")
        head.addWidget(title)
        head.addStretch(1)
        self.list_level = label("", "muted")
        head.addWidget(self.list_level)
        import_button = button("导入写作题", "secondary")
        import_button.clicked.connect(self._import)
        head.addWidget(import_button)
        self.list_layout.addLayout(head)
        self.list_body = Card()
        self.list_layout.addWidget(self.list_body)
        self.list_layout.addStretch(1)

    def _import(self) -> None:
        self.main.import_generic_material("writing")
        self.refresh()

    def refresh(self) -> None:
        self.list_level.setText(self.main.level)
        body = self.list_body.body
        while body.count():
            item = body.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        materials = self.main.db.list_materials("writing", self.main.level)
        if not materials:
            body.addWidget(empty_state("还没有写作题", "导入 JSON 写作题，或使用内置示范。"))
            return
        for row in materials:
            last = self.main.db.latest_completed_attempt(row["id"])
            unfinished = self.main.db.unfinished_attempt(row["id"])
            card = QFrame()
            card.setObjectName("card")
            line = QHBoxLayout(card)
            line.setContentsMargins(14, 12, 14, 12)
            text = QVBoxLayout()
            title_row = QHBoxLayout()
            title_row.addWidget(label(row["title"]))
            title_row.addWidget(pill(row["level"], "quiet"))
            if last:
                title_row.addWidget(pill("已提交", "soft"))
            title_row.addStretch(1)
            text.addLayout(title_row)
            text.addWidget(label(f"{row['source']} · {row['license']}", "muted"))
            line.addLayout(text, 1)
            mode = QComboBox()
            mode.addItems(["训练模式", "严格模式"])
            line.addWidget(mode)
            action = button("提交草稿" if unfinished else "开始写作", "primary")
            action.clicked.connect(
                lambda _=False, mid=row["id"], combo=mode, aid=unfinished["id"] if unfinished else None: self.open(
                    mid, attempt_id=aid, mode="strict" if combo.currentIndex() == 1 else "assisted"
                )
            )
            line.addWidget(action)
            body.addWidget(card)

    # --------------------------------------------------------------- session
    def _build_session(self) -> None:
        top = QHBoxLayout()
        self.back = button("← 返回列表", "ghost")
        self.back.clicked.connect(self._close)
        top.addWidget(self.back)
        self.title = label("", "pageTitle", wrap=False)
        self.title.setStyleSheet("font-size:17px;")
        top.addWidget(self.title, 1)
        self.mode_badge = pill("", "soft")
        top.addWidget(self.mode_badge)
        self.timer_label = label("00:00", "muted", wrap=False)
        self.timer_label.setMinimumWidth(110)
        top.addWidget(self.timer_label)
        self.pause = button("暂停计时", "secondary")
        self.pause.clicked.connect(self._toggle_timer)
        top.addWidget(self.pause)
        self.session_layout.addLayout(top)
        self.prompt_card = Card()
        self.session_layout.addWidget(self.prompt_card)
        body_row = QHBoxLayout()
        body_row.setSpacing(10)
        self.editor = QTextEdit()
        self.editor.setPlaceholderText("先写两句提纲，再展开成段。草稿会自动保存。")
        self.editor.textChanged.connect(self._text_changed)
        body_row.addWidget(self.editor, 3)
        self.side = Card()
        self.side.body.addWidget(label("提纲", "pageTitle"))
        self.outline = label("", "muted")
        self.side.body.addWidget(self.outline)
        self.side.body.addSpacing(8)
        self.side.body.addWidget(label("字数", "pageTitle"))
        self.words = label("0 词", "muted")
        self.side.body.addWidget(self.words)
        self.side.body.addSpacing(8)
        self.side.body.addWidget(label("自评量表（0–5）", "pageTitle"))
        self.scores = []
        for name in ("任务完成", "组织连贯", "语言准确"):
            row = QHBoxLayout()
            row.addWidget(label(name), 1)
            combo = QComboBox()
            combo.addItems([str(i) for i in range(6)])
            combo.setCurrentText("3")
            row.addWidget(combo)
            self.side.body.addLayout(row)
            self.scores.append(combo)
        self.side.body.addStretch(1)
        self.side_scroll = scroll_container(self.side)
        self.side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body_row.addWidget(self.side_scroll, 2)
        self.session_layout.addLayout(body_row, 1)
        bottom = QHBoxLayout()
        self.status = label("", "muted")
        bottom.addWidget(self.status, 1)
        self.submit_button = button("提交并对照范文", "primary")
        self.submit_button.clicked.connect(self._submit)
        bottom.addWidget(self.submit_button)
        self.session_layout.addLayout(bottom)
        self.sample_card = Card()
        self.sample_card.hide()
        self.session_layout.addWidget(self.sample_card)

    def open(self, material_id: str, attempt_id: str | None = None, review: bool = False, mode: str = "assisted") -> None:
        try:
            self.material = material_from_db(self.main.db, material_id)
        except KeyError:
            return
        if self.material.get("material_type") != "writing":
            return
        self.mode = mode
        self.review_mode = review
        self.result = None
        self.sample_card.hide()
        self.title.setText(self.material["title"])
        if review:
            self.session = None
            self.result = self.main.db.get_attempt(attempt_id) if attempt_id else self.main.db.latest_completed_attempt(material_id)
        else:
            self.session = PracticeSession(self.main.db, self.material, mode=mode, resume=True, attempt_id=attempt_id)
            if self.session.already_completed:
                self.review_mode = True
                self.result = self.main.db.get_attempt(self.session.attempt_id)
        self.mode_badge.setText("严格模式" if self.mode == "strict" and not self.review_mode else ("查看上次" if self.review_mode else "训练模式"))
        clear_layout(self.prompt_card.body)
        prompt_title = label("题目", "pageTitle")
        prompt_title.setStyleSheet("font-size:15px;")
        self.prompt_card.body.addWidget(prompt_title)
        self.prompt_card.body.addWidget(label(self.material["prompt"]))
        info = label(f"建议 {self.material.get('minutes', 30)} 分钟 · 至少 {self.material.get('min_words', 120)} 词", "muted")
        self.prompt_card.body.addWidget(info)
        self.outline.setText("\n".join(f"{i + 1}. {item}" for i, item in enumerate(self.material.get("outline", []))) or "本题无提纲")
        text = self.session.text if self.session else ""
        if self.review_mode and self.result is not None:
            draft = self.result["draft_json"] or "{}"
            import json

            try:
                text = json.loads(draft).get("text", "")
            except ValueError:
                text = ""
        self.editor.blockSignals(True)
        self.editor.setPlainText(text)
        self.editor.blockSignals(False)
        self.editor.setReadOnly(self.review_mode)
        self.editor.setVisible(True)
        self.side.setVisible(not (self.mode == "strict" and not self.review_mode))
        self.submit_button.setVisible(not self.review_mode)
        self._seconds = 0
        if self.session is not None:
            self._seconds = max(0, self.session.elapsed_ms() // 1000)
        self._timer.start()
        self._save_timer.start()
        self._update_timer()
        self._update_words()
        if self.review_mode:
            self._show_sample()
            if self.result is not None:
                self.status.setText(f"已提交 · 自评 {float(self.result['score'] or 0):.2f}/5")
        else:
            self.status.setText("草稿自动保存；提交前不显示范文。")
        self.stack.setCurrentWidget(self.session_page)

    def _tick(self) -> None:
        self._seconds += 1
        self._update_timer()

    def _update_timer(self) -> None:
        target = int(self.material.get("minutes", 30) * 60) if self.material else 0
        self.timer_label.setText(f"{self._seconds // 60:02d}:{self._seconds % 60:02d}" + (f" / {target // 60:02d}:00" if target else ""))
        if target and self._seconds >= target and self.session is not None and not self.review_mode:
            self.status.setText("已到达建议时长；可以继续写，也可以提交。")

    def _toggle_timer(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self.pause.setText("继续计时")
        else:
            self._timer.start()
            self.pause.setText("暂停计时")

    def _text_changed(self) -> None:
        self._update_words()
        if self.session is not None and not self.review_mode:
            self.session.set_text(self.editor.toPlainText())

    def _update_words(self) -> None:
        text = self.editor.toPlainText()
        words = len(re.findall(r"[A-Za-z][A-Za-z'’-]*", text))
        self.words.setText(f"{words} 词")

    def _save(self) -> None:
        if self.session is None or self.review_mode:
            return
        self.session.set_text(self.editor.toPlainText())
        self.session.save()

    def _submit(self) -> None:
        if self.session is None:
            return
        text = self.editor.toPlainText().strip()
        if not text:
            QMessageBox.information(self, "还不能提交", "先写一段草稿再提交。")
            return
        if self.session.elapsed_ms() < 60_000:
            answer = QMessageBox.question(
                self,
                "确认提交",
                "开始不到 1 分钟，确定现在提交吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.session.set_text(text)
        scores = {label: int(combo.currentText()) for label, combo in zip(("任务完成", "组织连贯", "语言准确"), self.scores)}
        self.session.submit_text(scores)
        self.review_mode = True
        self.result = self.main.db.get_attempt(self.session.attempt_id)
        self.editor.setReadOnly(True)
        self.submit_button.setVisible(False)
        self.side.setVisible(True)
        self.mode_badge.setText(f"已提交 · 自评 {self.result['score']:.2f}/5")
        self.status.setText("范文与量表已展开；草稿已保存。")
        self._timer.stop()
        self._show_sample()

    def _show_sample(self) -> None:
        clear_layout(self.sample_card.body)
        self.sample_card.body.addWidget(label("参考范文", "pageTitle"))
        sample = self.material.get("sample", "")
        text = QLabel(sample or "本题未提供范文。")
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.setStyleSheet("line-height:1.6;")
        self.sample_card.body.addWidget(text)
        rubric = "、".join(self.material.get("rubric", []))
        self.sample_card.body.addWidget(label(f"量表维度：{rubric}", "muted"))
        self.sample_card.show()

    def reset_session(self) -> None:
        self._timer.stop()
        self._save_timer.stop()
        self.session = None
        self.material = None
        self.result = None
        self.review_mode = False
        self.stack.setCurrentWidget(self.list_page)

    def _close(self) -> None:
        self._save()
        self.reset_session()
        self.refresh()
