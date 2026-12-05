"""Translation panel: Chinese source, draft, information-point check, reference."""
from __future__ import annotations

import json
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..content import material_from_db
from ..session import PracticeSession
from .components import Card, button, empty_state, label, pill, scroll_container


class PointRow(QWidget):
    """A checkbox with a wrapping label; the whole row is clickable."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(8)
        self.check = QCheckBox()
        self.check.setAccessibleName(text)
        row.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)
        self.text_label = label(text, "muted")
        self.text_label.setWordWrap(True)
        row.addWidget(self.text_label, 1)

    def isChecked(self) -> bool:
        return self.check.isChecked()

    def setChecked(self, value: bool) -> None:
        self.check.setChecked(value)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.check.toggle()
        super().mousePressEvent(event)


class TranslationPanel(QWidget):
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
        self.checkboxes: list[QCheckBox] = []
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

    def _build_list(self) -> None:
        head = QHBoxLayout()
        title = label("翻译对照", "pageTitle")
        title.setStyleSheet("font-size:17px;")
        head.addWidget(title)
        head.addStretch(1)
        self.list_level = label("", "muted")
        head.addWidget(self.list_level)
        import_button = button("导入翻译题", "secondary")
        import_button.clicked.connect(self._import)
        head.addWidget(import_button)
        self.list_layout.addLayout(head)
        self.list_body = Card()
        self.list_layout.addWidget(self.list_body)
        self.list_layout.addStretch(1)

    def _import(self) -> None:
        self.main.import_generic_material("translation")
        self.refresh()

    def refresh(self) -> None:
        self.list_level.setText(self.main.level)
        body = self.list_body.body
        while body.count():
            item = body.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        materials = self.main.db.list_materials("translation", self.main.level)
        if not materials:
            body.addWidget(empty_state("还没有翻译题", "导入 JSON 翻译题，或使用内置示范。"))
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
                title_row.addWidget(pill(f"上次 {float(last['score'] or 0):.1f}/5", "warn"))
            title_row.addStretch(1)
            text.addLayout(title_row)
            text.addWidget(label(f"{row['source']} · {row['license']}", "muted"))
            line.addLayout(text, 1)
            mode = QComboBox()
            mode.addItems(["训练模式", "严格模式"])
            line.addWidget(mode)
            action = button("继续" if unfinished else "开始", "primary")
            action.clicked.connect(
                lambda _=False, mid=row["id"], combo=mode, aid=unfinished["id"] if unfinished else None: self.open(
                    mid, attempt_id=aid, mode="strict" if combo.currentIndex() == 1 else "assisted"
                )
            )
            line.addWidget(action)
            body.addWidget(card)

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
        body = QHBoxLayout()
        body.setSpacing(10)
        self.source_card = Card()
        self.source_card.body.addWidget(label("中文原文", "pageTitle"))
        self.source_label = label("")
        self.source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.source_label.setStyleSheet("font-size:16px; line-height:1.8;")
        self.source_label.setWordWrap(True)
        self.source_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.source_card.body.addWidget(self.source_label)
        self.source_card.setMinimumWidth(320)
        self.source_card.body.addStretch(1)
        self.source_scroll = scroll_container(self.source_card)
        self.source_scroll.setMinimumWidth(330)
        body.addWidget(self.source_scroll, 1)
        right_widget = QWidget()
        right = QVBoxLayout(right_widget)
        right.setContentsMargins(0, 0, 0, 0)
        self.editor = QTextEdit()
        self.editor.setPlaceholderText("写出你的英文译文。草稿会自动保存。")
        self.editor.setMinimumHeight(180)
        self.editor.textChanged.connect(self._text_changed)
        right.addWidget(self.editor, 1)
        self.point_card = Card()
        self.point_card.body.addWidget(label("信息点自查", "pageTitle"))
        self.point_note = label("提交后逐项核对是否覆盖。", "muted")
        self.point_card.body.addWidget(self.point_note)
        right.addWidget(self.point_card)
        self.right_scroll = scroll_container(right_widget)
        body.addWidget(self.right_scroll, 2)
        self.session_layout.addLayout(body, 1)
        bottom = QHBoxLayout()
        self.status = label("", "muted")
        bottom.addWidget(self.status, 1)
        self.submit_button = button("提交并看参考译文", "primary")
        self.submit_button.clicked.connect(self._submit)
        bottom.addWidget(self.submit_button)
        self.session_layout.addLayout(bottom)
        self.reference_card = Card()
        self.reference_card.hide()
        self.session_layout.addWidget(self.reference_card)

    def open(self, material_id: str, attempt_id: str | None = None, review: bool = False, mode: str = "assisted") -> None:
        try:
            self.material = material_from_db(self.main.db, material_id)
        except KeyError:
            return
        if self.material.get("material_type") != "translation":
            return
        self.mode = mode
        self.review_mode = review
        self.result = None
        self.reference_card.hide()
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
        self.source_label.setText(self.material.get("source_text", ""))
        text = self.session.text if self.session else ""
        if self.review_mode and self.result is not None:
            try:
                text = json.loads(self.result["draft_json"] or "{}").get("text", "")
            except ValueError:
                text = ""
        self.editor.blockSignals(True)
        self.editor.setPlainText(text)
        self.editor.blockSignals(False)
        self.editor.setReadOnly(self.review_mode)
        self.point_card.setVisible(not (self.mode == "strict" and not self.review_mode))
        self._build_points()
        self.submit_button.setVisible(not self.review_mode)
        self._seconds = max(0, self.session.elapsed_ms() // 1000) if self.session else 0
        self._timer.start()
        self._save_timer.start()
        self._update_timer()
        if self.review_mode:
            self._show_reference()
            if self.result is not None:
                self.status.setText(f"已提交 · 自查 {float(self.result['score'] or 0):.1f}/5")
        else:
            self.status.setText("先保证信息完整，再调整表达。")
        self.stack.setCurrentWidget(self.session_page)

    def _build_points(self) -> None:
        body = self.point_card.body
        while body.count() > 2:
            item = body.takeAt(2)
            if item.widget():
                item.widget().deleteLater()
        self.checkboxes = []
        for point in self.material.get("points", []):
            row = PointRow(point)
            row.setChecked(self.review_mode)
            self.checkboxes.append(row)
            body.addWidget(row)

    def _tick(self) -> None:
        self._seconds += 1
        self._update_timer()

    def _update_timer(self) -> None:
        target = int(self.material.get("minutes", 30) * 60) if self.material else 0
        self.timer_label.setText(f"{self._seconds // 60:02d}:{self._seconds % 60:02d}" + (f" / {target // 60:02d}:00" if target else ""))

    def _toggle_timer(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self.pause.setText("继续计时")
        else:
            self._timer.start()
            self.pause.setText("暂停计时")

    def _text_changed(self) -> None:
        if self.session is not None and not self.review_mode:
            self.session.set_text(self.editor.toPlainText())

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
            QMessageBox.information(self, "还不能提交", "先写出译文再提交。")
            return
        checked = sum(1 for check in self.checkboxes if check.isChecked())
        total = len(self.checkboxes) or 1
        score = round(checked / total * 5, 2)
        self.session.set_text(text)
        self.session.submit_text({"信息完整": score})
        self.review_mode = True
        self.result = self.main.db.get_attempt(self.session.attempt_id)
        self.editor.setReadOnly(True)
        self.submit_button.setVisible(False)
        self.point_card.setVisible(True)
        self.mode_badge.setText(f"已提交 · 自查 {score:.1f}/5")
        self.status.setText("参考译文已展开；对照信息点看漏译和误译。")
        self._timer.stop()
        self._show_reference()

    def _show_reference(self) -> None:
        body = self.reference_card.body
        while body.count():
            item = body.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        body.addWidget(label("参考译文", "pageTitle"))
        reference = label(self.material.get("reference", ""))
        reference.setWordWrap(True)
        reference.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        reference.setStyleSheet("font-size:15px; line-height:1.7;")
        body.addWidget(reference)
        body.addWidget(label("合理同义表达不必与参考完全一致；先核对人、事、时间与逻辑关系。", "muted"))
        self.reference_card.show()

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
