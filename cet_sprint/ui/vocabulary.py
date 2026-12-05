"""Vocabulary panel: due queue, reveal, four ratings and wrong-card review."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..db import RATINGS
from .components import Card, button, label


class VocabularyPanel(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.state = {"card": None, "shown": False, "last": None}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        top = QHBoxLayout()
        self.progress = label("", "muted")
        top.addWidget(self.progress, 1)
        self.misses = QCheckBox("错词复盘")
        self.misses.toggled.connect(self.refresh)
        top.addWidget(self.misses)
        demo = button("导入演示词", "secondary")
        demo.clicked.connect(self._import_demo)
        top.addWidget(demo)
        local = button("导入本地词表", "secondary")
        local.clicked.connect(self._import_local)
        top.addWidget(local)
        layout.addLayout(top)
        self.feedback = label("", "muted")
        self.feedback.hide()
        layout.addWidget(self.feedback)
        card = Card(padding=24)
        layout.addWidget(card, 1)
        self.card_scroll = QScrollArea()
        self.card_scroll.setWidgetResizable(True)
        self.card_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.card_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        self.card_body = QVBoxLayout(inner)
        self.card_body.setContentsMargins(8, 6, 8, 6)
        self.card_body.setSpacing(10)
        self.word = label("", "word")
        self.word.setStyleSheet("font-size:42px; font-weight:700; color:#153B30;")
        self.info = label("", "muted")
        self.gloss = label("")
        self.gloss.setStyleSheet("font-size:17px;")
        self.source = label("", "muted")
        for widget in (self.word, self.info, self.gloss, self.source):
            self.card_body.addWidget(widget)
        self.card_body.addStretch(1)
        self.card_scroll.setWidget(inner)
        card.body.addWidget(self.card_scroll)
        self.reveal = button("揭晓释义", "primary")
        self.reveal.setToolTip("空格揭晓；1–4 记录复习反馈")
        self.reveal.clicked.connect(self.show_answer)
        layout.addWidget(self.reveal)
        feet = QHBoxLayout()
        feet.setSpacing(8)
        self.buttons = {}
        for key, text in zip(RATINGS, ("1 忘了", "2 困难", "3 记得", "4 熟练")):
            btn = button(text, "secondary")
            btn.clicked.connect(lambda _=False, r=key: self.save(r))
            self.buttons[key] = btn
            feet.addWidget(btn)
        layout.addLayout(feet)
        note = label("固定间隔试用：10 分钟 / 1 天 / 3 天 / 7 天。当前未使用 FSRS。", "muted")
        layout.addWidget(note)
        for index, (key, _) in enumerate(RATINGS.items(), 1):
            QShortcut(QKeySequence(str(index)), self, activated=lambda r=key: self.save(r))
        self._queue: list = []

    # --------------------------------------------------------------- actions
    def _import_demo(self) -> None:
        self.main.import_vocabulary_demo()
        self.refresh()

    def _import_local(self) -> None:
        self.main.import_vocabulary_file()
        self.refresh()

    def refresh(self) -> None:
        now = int(time.time())
        level = self.main.level
        self._queue = self.main.db.cards(level, now, self.misses.isChecked())
        if self.misses.isChecked() and len(self._queue) > 1 and self._queue[0]["id"] == self.state["last"]:
            self._queue = self._queue[1:] + self._queue[:1]
        self.state.update(card=self._queue[0] if self._queue else None, shown=False)
        card = self.state["card"]
        self.progress.setText(
            f"{level} · {'待复盘' if self.misses.isChecked() else '待复习'} {len(self._queue)} 张"
        )
        if card is None:
            self.word.setText("暂无待学词卡")
            self.info.setText("可以导入词表，或关闭错词复盘查看正常队列。")
            self.gloss.clear()
            self.source.clear()
            self.reveal.setEnabled(False)
        else:
            self.word.setText(card["word"])
            self.info.setText(card["ipa"] or "（无音标）")
            self.gloss.setText("先回忆，再揭晓。")
            self.source.clear()
            self.card_scroll.verticalScrollBar().setValue(0)
            self.reveal.setEnabled(True)
        for btn in self.buttons.values():
            btn.setEnabled(False)

    def show_answer(self) -> None:
        card = self.state["card"]
        if card is None:
            return
        self.state["shown"] = True
        self.gloss.setText(card["gloss"] or "此词只有词头，释义待补。可以按拼写和熟悉度练习。")
        source = card["source"] or "本地导入"
        page = f" · PDF 第 {card['page']} 页" if card["page"] else ""
        sentence = card["sentence"] or ""
        self.source.setText(f"来源：{source}{page}" + (f"\n原句：{sentence}" if sentence else ""))
        for btn in self.buttons.values():
            btn.setEnabled(True)

    def save(self, rating: str) -> None:
        if not self.state["shown"] or self.state["card"] is None:
            return
        card_id = self.state["card"]["id"]
        self.state["last"] = card_id
        self.main.db.rate_card(card_id, rating, int(time.time()), mode="vocab")
        self.refresh()

    def set_feedback(self, text: str) -> None:
        self.feedback.setText(text)
        self.feedback.setVisible(bool(text))
