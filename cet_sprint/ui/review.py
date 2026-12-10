"""Review page: due cards and wrong questions grouped by module."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..stats import KIND_LABELS
from .components import Card, PageHeader, button, empty_state, label, pill


class ReviewPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(28, 22, 28, 22)
        self.layout.setSpacing(14)
        self.header = PageHeader("复习", "先处理到期与错题，再开新题。")
        self.go_vocab = button("去词卡复习", "primary")
        self.go_vocab.clicked.connect(lambda: self.main.open_practice("vocabulary"))
        self.header.actions.addWidget(self.go_vocab)
        self.layout.addWidget(self.header)
        self.tabs = QTabWidget()
        self.layout.addWidget(self.tabs, 1)
        self.vocab_tab = QWidget()
        self.vocab_layout = QVBoxLayout(self.vocab_tab)
        self.vocab_card = Card()
        vocab_row = QHBoxLayout()
        self.vocab_level = pill("", "soft")
        self.vocab_due = label("", "pageTitle")
        self.vocab_misses = pill("", "warn")
        self.vocab_totals = label("", "muted", wrap=False)
        vocab_row.addWidget(self.vocab_level)
        vocab_row.addWidget(self.vocab_due)
        vocab_row.addWidget(self.vocab_misses)
        vocab_row.addStretch(1)
        vocab_row.addWidget(self.vocab_totals)
        self.vocab_card.body.addLayout(vocab_row)
        self.vocab_card.body.addWidget(label("词卡评分是自评；题型掌握仍以独立答题记录为准。", "muted"))
        self.vocab_layout.addWidget(self.vocab_card)
        self.vocab_layout.addStretch(1)
        self.listening_tab = QWidget()
        self.listening_layout = QVBoxLayout(self.listening_tab)
        self.reading_tab = QWidget()
        self.reading_layout = QVBoxLayout(self.reading_tab)
        for title, page in (
            ("到期词卡", self.vocab_tab),
            ("听力错题", self.listening_tab),
            ("阅读错题", self.reading_tab),
        ):
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setWidget(page)
            self.tabs.addTab(area, title)

    def refresh(self) -> None:
        self.refresh_vocab()
        self._refresh_wrong(self.listening_layout, "listening")
        self._refresh_wrong(self.reading_layout, "reading")

    def _clear(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def refresh_vocab(self) -> None:
        stats = self.main.db.vocabulary_stats(self.main.level)
        self.vocab_level.setText(self.main.level)
        self.vocab_due.setText(f"到期 {stats['due']} 张")
        self.vocab_misses.setText(f"错词 {stats['misses']} 张")
        self.vocab_totals.setText(f"共 {stats['total']} 张 · 已复习 {stats['reviews']} 次")

    def _refresh_wrong(self, layout, kind: str) -> None:
        self._clear(layout)
        rows = self.main.db.wrong_answers(kind, limit=40)
        if not rows:
            layout.addWidget(empty_state("没有记录到错题", "完成一次练习后，这里会列出答错的题目和错因。"))
            layout.addStretch(1)
            return
        head = QHBoxLayout()
        head.addWidget(label(f"{KIND_LABELS.get(kind, kind)}错题 {len(rows)} 道", "pageTitle"))
        head.addStretch(1)
        layout.addLayout(head)
        for row in rows:
            card = QFrame()
            card.setObjectName("card")
            line = QHBoxLayout(card)
            line.setContentsMargins(14, 10, 14, 10)
            text = QVBoxLayout()
            title_row = QHBoxLayout()
            title_row.addWidget(label(row["title"]))
            title_row.addWidget(pill(f"第 {int(row['ordinal']) + 1} 题", "soft"))
            if row["error_cause"]:
                title_row.addWidget(pill(row["error_cause"], "warn"))
            title_row.addStretch(1)
            text.addLayout(title_row)
            when = datetime.fromtimestamp(int(row["completed_at"] or 0)).strftime("%m-%d %H:%M")
            text.addWidget(label(f"{row['level']} · {row['mode']} · {when}", "muted"))
            line.addLayout(text, 1)
            action = button("回看这道题", "secondary")
            action.clicked.connect(
                lambda _=False, k=kind, aid=row["attempt_id"], qidx=int(row["ordinal"]): self.main.open_material(
                    k, self._material_id(aid), review=True, attempt_id=aid, question_index=qidx
                )
            )
            line.addWidget(action)
            layout.addWidget(card)
        layout.addStretch(1)

    def _material_id(self, attempt_id: str) -> str:
        attempt = self.main.db.get_attempt(attempt_id)
        return attempt["material_id"] if attempt else ""
