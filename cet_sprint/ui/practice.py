"""Practice page hosting the five training panels."""
from __future__ import annotations

from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from .listening import ListeningPanel
from .reading import ReadingPanel
from .translation import TranslationPanel
from .vocabulary import VocabularyPanel
from .writing import WritingPanel

ORDER = ["vocabulary", "listening", "reading", "writing", "translation"]


class PracticePage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 14, 24, 18)
        self.tabs = QTabWidget()
        self.panels = {
            "vocabulary": VocabularyPanel(main),
            "listening": ListeningPanel(main),
            "reading": ReadingPanel(main),
            "writing": WritingPanel(main),
            "translation": TranslationPanel(main),
        }
        self.tabs.addTab(self.panels["vocabulary"], "词汇")
        self.tabs.addTab(self.panels["listening"], "听力")
        self.tabs.addTab(self.panels["reading"], "阅读")
        self.tabs.addTab(self.panels["writing"], "写作")
        self.tabs.addTab(self.panels["translation"], "翻译")
        layout.addWidget(self.tabs)

    def open_kind(self, kind: str) -> None:
        if kind in self.panels:
            self.tabs.setCurrentWidget(self.panels[kind])

    def open_material(
        self,
        kind: str,
        material_id: str,
        attempt_id: str | None = None,
        review: bool = False,
        mode: str = "assisted",
        question_index: int | None = None,
    ) -> None:
        self.open_kind(kind)
        panel = self.panels.get(kind)
        if panel is None:
            return
        if kind == "listening":
            panel.open(material_id, attempt_id=attempt_id, review=review, mode=mode, question_index=question_index)
        elif kind == "reading":
            panel.open(material_id, attempt_id=attempt_id, review=review, mode=mode, question_index=question_index)
        elif kind == "writing":
            panel.open(material_id, attempt_id=attempt_id, review=review, mode=mode)
        elif kind == "translation":
            panel.open(material_id, attempt_id=attempt_id, review=review, mode=mode)

    def refresh(self) -> None:
        for panel in self.panels.values():
            panel.refresh()
