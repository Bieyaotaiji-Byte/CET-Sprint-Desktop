"""Writing panel: prompt, outline, timer, autosaved draft and rubric self-check."""
from __future__ import annotations

import json
import re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..content import material_from_db
from ..session import PracticeSession
from .components import Card, button, clear_layout, empty_state, label, pill, scroll_container

RUBRIC_DIMS = ("任务完成", "组织连贯", "语言准确")
UNRATED_LABEL = "未评分"
WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’-]*")


def count_writing_words(text: str, starter_sentence: str = "") -> tuple[int, bool]:
    """Count English words, deducting a single exact leading starter sentence at a whitespace boundary."""
    starter = starter_sentence.strip()
    if starter:
        tokens = starter.split()
        pattern = r"\A\s*" + r"\s+".join(re.escape(tok) for tok in tokens) + r"(?=\s|\Z)"
        match = re.match(pattern, text)
        if match is not None:
            return len(WORD_RE.findall(text[match.end():])), True
    return len(WORD_RE.findall(text)), False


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
            if unfinished:
                mode.setCurrentIndex(1 if unfinished["mode"] == "strict" else 0)
                mode.setEnabled(False)
            line.addWidget(mode)
            if unfinished:
                action = button("继续草稿", "primary")
                action.clicked.connect(
                    lambda _=False, mid=row["id"], aid=unfinished["id"], saved_mode=unfinished["mode"]: self.open(
                        mid, attempt_id=aid, mode=saved_mode
                    )
                )
            else:
                action = button("开始写作", "primary")
                action.clicked.connect(
                    lambda _=False, mid=row["id"], combo=mode: self.open(
                        mid, mode="strict" if combo.currentIndex() == 1 else "assisted"
                    )
                )
            line.addWidget(action)
            if last:
                review = button("查看上次", "secondary")
                review.clicked.connect(
                    lambda _=False, mid=row["id"], aid=last["id"]: self.open(mid, attempt_id=aid, review=True)
                )
                line.addWidget(review)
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
        self.words = label("0 词", "muted", wrap=False)
        self.words.setMinimumWidth(56)
        top.addWidget(self.words)
        self.timer_label = label("00:00", "muted", wrap=False)
        self.timer_label.setMinimumWidth(110)
        top.addWidget(self.timer_label)
        self.pause = button("暂停计时", "secondary")
        self.pause.clicked.connect(self._toggle_timer)
        top.addWidget(self.pause)
        self.session_layout.addLayout(top)
        self.prompt_card = Card()
        self.session_layout.addWidget(self.prompt_card)
        self.starter_box = Card()
        starter_head = QHBoxLayout()
        starter_title = label("给定开头句", "pageTitle")
        starter_title.setStyleSheet("font-size:14px;")
        starter_head.addWidget(starter_title)
        starter_head.addWidget(pill("不计入词数", "soft"))
        starter_head.addStretch(1)
        self.starter_box.body.addLayout(starter_head)
        self.starter_text = label("")
        self.starter_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.starter_box.body.addWidget(self.starter_text)
        self.starter_rule = label("", "muted")
        self.starter_box.body.addWidget(self.starter_rule)
        self.starter_box.hide()
        self.session_layout.addWidget(self.starter_box)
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
        self.side.body.addWidget(label("自评量表（0–5）", "pageTitle"))
        self.rubric_note = label("练习自评，不折算 CET 报道分。", "muted")
        self.side.body.addWidget(self.rubric_note)
        self.scores: list[QComboBox] = []
        for name in RUBRIC_DIMS:
            row = QHBoxLayout()
            row.addWidget(label(name), 1)
            combo = QComboBox()
            combo.addItem(UNRATED_LABEL, None)
            for val in range(6):
                combo.addItem(str(val), val)
            combo.setCurrentIndex(0)
            row.addWidget(combo)
            self.side.body.addLayout(row)
            self.scores.append(combo)
        self.save_rubric_button = button("保存自评", "secondary")
        self.save_rubric_button.clicked.connect(self._save_rubric)
        self.save_rubric_button.hide()
        self.side.body.addWidget(self.save_rubric_button)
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

    def _outline_text(self) -> str:
        if not self.material:
            return ""
        return "\n".join(f"{i + 1}. {item}" for i, item in enumerate(self.material.get("outline", []))) or "本题无提纲"

    def _stored_rubric(self, row) -> dict[str, int]:
        if row is None:
            return {}
        for key in ("assistance_json", "draft_json"):
            try:
                payload = json.loads(row[key] or "{}")
            except (TypeError, ValueError, KeyError):
                payload = {}
            rubric = payload.get("rubric") if isinstance(payload, dict) else None
            if isinstance(rubric, dict) and rubric:
                out: dict[str, int] = {}
                for dim, val in rubric.items():
                    if type(val) is int and 0 <= val <= 5:
                        out[dim] = val
                if out:
                    return out
        return {}

    def _reset_rubric_controls(self, stored: dict[str, int] | None = None) -> None:
        stored = stored or {}
        for dim, combo in zip(RUBRIC_DIMS, self.scores):
            combo.blockSignals(True)
            val = stored.get(dim)
            if type(val) is int and 0 <= val <= 5:
                idx = combo.findData(val)
                combo.setCurrentIndex(idx if idx >= 0 else 0)
            else:
                combo.setCurrentIndex(0)
            combo.blockSignals(False)

    def _selected_rubric(self) -> tuple[dict[str, int], bool]:
        selected: dict[str, int] = {}
        for dim, combo in zip(RUBRIC_DIMS, self.scores):
            data = combo.currentData()
            if type(data) is int and 0 <= data <= 5:
                selected[dim] = data
        return selected, len(selected) == len(RUBRIC_DIMS)

    def _format_submitted_badge(self, row) -> str:
        if row is None or row["score"] is None:
            return "已提交 · 未自评"
        return f"已提交 · 自评 {float(row['score']):.2f}/5"

    def open(self, material_id: str, attempt_id: str | None = None, review: bool = False, mode: str = "assisted") -> None:
        if self.session is not None and not self.review_mode:
            self._save()
        try:
            material = material_from_db(self.main.db, material_id)
        except KeyError:
            return
        if material.get("material_type") != "writing":
            return
        result_row = None
        session = None
        resolved_mode = mode
        resolved_review = review
        if review:
            try:
                if attempt_id is not None:
                    result_row = self.main.db.get_attempt_for_material(
                        attempt_id, material_id, kind="writing", status="completed"
                    )
                else:
                    result_row = self.main.db.latest_completed_attempt(material_id)
                    if result_row is None:
                        raise ValueError("暂无已提交写作记录")
            except ValueError as exc:
                self.reset_session()
                self.status.setText(str(exc))
                self.refresh()
                return
            resolved_mode = result_row["mode"]
        else:
            try:
                session = PracticeSession(self.main.db, material, mode=mode, resume=True, attempt_id=attempt_id)
            except ValueError as exc:
                self.reset_session()
                self.status.setText(str(exc))
                self.refresh()
                return
            resolved_mode = session.mode
            if session.already_completed:
                resolved_review = True
                result_row = self.main.db.get_attempt(session.attempt_id)
        self.material = material
        self.mode = resolved_mode
        self.review_mode = resolved_review
        self.session = session
        self.result = result_row
        self.sample_card.hide()
        self.title.setText(self.material["title"])
        strict_active = self.mode == "strict" and not self.review_mode
        if self.review_mode:
            self.mode_badge.setText(self._format_submitted_badge(self.result))
        else:
            self.mode_badge.setText("严格模式" if strict_active else "训练模式")
        clear_layout(self.prompt_card.body)
        prompt_title = label("题目", "pageTitle")
        prompt_title.setStyleSheet("font-size:15px;")
        self.prompt_card.body.addWidget(prompt_title)
        self.prompt_card.body.addWidget(label(self.material["prompt"]))
        info = label(f"建议 {self.material.get('minutes', 30)} 分钟 · 至少 {self.material.get('min_words', 120)} 词", "muted")
        self.prompt_card.body.addWidget(info)
        starter = str(self.material.get("starter_sentence") or "").strip()
        if starter:
            self.starter_text.setText(starter)
            self.starter_rule.setText(
                "可直接从续写开始；若正文以完整给定开头句起笔（大小写与标点一致，允许空白差异），统计词数时自动扣减一次，不改动你的原文。"
            )
            self.starter_box.show()
        else:
            self.starter_text.setText("")
            self.starter_rule.setText("")
            self.starter_box.hide()
        self.outline.setText("" if strict_active else self._outline_text())
        self._reset_rubric_controls(self._stored_rubric(self.result) if self.review_mode else None)
        text = self.session.text if self.session else ""
        if self.review_mode and self.result is not None:
            draft = self.result["draft_json"] or "{}"
            try:
                text = json.loads(draft).get("text", "")
            except ValueError:
                text = ""
        self.editor.blockSignals(True)
        self.editor.setPlainText(text)
        self.editor.blockSignals(False)
        self.editor.setReadOnly(self.review_mode)
        self.editor.setVisible(True)
        self.side.setVisible(not strict_active)
        self.submit_button.setVisible(not self.review_mode)
        self.save_rubric_button.setVisible(self.review_mode and self.result is not None)
        self._seconds = 0
        if self.session is not None:
            self._seconds = max(0, self.session.elapsed_ms() // 1000)
        if self.review_mode:
            self._timer.stop()
            self._save_timer.stop()
        else:
            self._timer.start()
            self._save_timer.start()
        self._update_timer()
        self._update_words()
        if self.review_mode:
            self._show_sample()
            self.status.setText(f"{self._format_submitted_badge(self.result)}（练习自评，不折算 CET 报道分）。")
        else:
            self.status.setText("严格模式隐藏提纲、范文与量表；草稿自动保存。" if strict_active else "草稿自动保存；提交前不显示范文。")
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
        starter = str(self.material.get("starter_sentence") or "") if self.material else ""
        words, deducted = count_writing_words(text, starter)
        self.words.setText(f"{words} 词")
        self.words.setToolTip("已自动扣减开头处完整匹配的一次给定句，原文未改动。" if deducted else "")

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
        rubric_to_save: dict[str, int] | None = None
        if self.mode != "strict":
            selected, complete = self._selected_rubric()
            if complete:
                rubric_to_save = selected
        self.session.submit_text(rubric_to_save)
        self.review_mode = True
        self.result = self.main.db.get_attempt(self.session.attempt_id)
        self.editor.setReadOnly(True)
        self.submit_button.setVisible(False)
        self.outline.setText(self._outline_text())
        self._reset_rubric_controls(self._stored_rubric(self.result))
        self.side.setVisible(True)
        self.save_rubric_button.setVisible(True)
        self.mode_badge.setText(self._format_submitted_badge(self.result))
        if self.result is not None and self.result["score"] is not None:
            self.status.setText(
                f"范文与量表已展开；自评 {float(self.result['score']):.2f}/5 已随提交保存，可继续调整后点击「保存自评」（练习自评，不折算 CET 报道分）。"
            )
        else:
            self.status.setText(
                "范文与量表已展开；当前未自评，如需记录请选择全部 3 项后点击「保存自评」（练习自评，不折算 CET 报道分）。"
            )
        self._timer.stop()
        self._save_timer.stop()
        self._show_sample()

    def _save_rubric(self) -> bool:
        if not self.review_mode or self.result is None or self.material is None:
            return False
        selected, complete = self._selected_rubric()
        if not complete:
            self.status.setText("请先为全部 3 项维度选择 0–5 分后再保存自评。")
            return False
        score = round(sum(selected.values()) / len(selected), 2)
        self.main.db.save_completed_rubric(
            self.result["id"],
            selected,
            score=score,
            total=len(selected),
            material_id=self.material["id"],
        )
        self.result = self.main.db.get_attempt(self.result["id"])
        self.mode_badge.setText(self._format_submitted_badge(self.result))
        self.status.setText("自评已保存（练习自评，不折算 CET 报道分）。")
        return True

    def _show_sample(self) -> None:
        clear_layout(self.sample_card.body)
        self.sample_card.body.addWidget(label("参考范文（原创示例，非官方标准答案）", "pageTitle"))
        sample = self.material.get("sample", "")
        text = QLabel(sample or "本题未提供范文。")
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.setStyleSheet("line-height:1.6;")
        self.sample_card.body.addWidget(text)
        rubric = "、".join(self.material.get("rubric", []))
        self.sample_card.body.addWidget(label(f"量表维度：{rubric} · 练习自评，不折算 CET 报道分", "muted"))
        self.sample_card.show()

    def reset_session(self) -> None:
        self._timer.stop()
        self._save_timer.stop()
        self._reset_rubric_controls(None)
        self.save_rubric_button.hide()
        self.sample_card.hide()
        self.starter_text.setText("")
        self.starter_rule.setText("")
        self.starter_box.hide()
        self.words.setToolTip("")
        self.session = None
        self.material = None
        self.result = None
        self.review_mode = False
        self.stack.setCurrentWidget(self.list_page)

    def _close(self) -> None:
        self._save()
        self.reset_session()
        self.refresh()
