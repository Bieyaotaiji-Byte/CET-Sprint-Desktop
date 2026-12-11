"""Today page: one concrete task, continuation and quick entry points."""
from __future__ import annotations

from datetime import date, datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..scheduler import build_plan, day_key
from ..stats import KIND_LABELS, progress_summary
from .components import Card, ElidedLabel, Metric, PageHeader, button, label, pill


def _clear_layout(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        else:
            child_layout = item.layout()
            if child_layout is not None:
                _clear_layout(child_layout)
                child_layout.setParent(None)
                child_layout.deleteLater()


class PlanRow(QFrame):
    def __init__(self, item: dict, on_start, parent=None, unfinished=None):
        super().__init__(parent)
        self.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        kind = QLabel(KIND_LABELS.get(item["kind"], item.get("kind", "任务")))
        kind.setStyleSheet("font-weight:600; color:#1D5B49;")
        title_row.addWidget(kind)
        title = ElidedLabel("planTitle")
        title.setStyleSheet("font-weight:600;")
        title.setText(item["title"])
        title_row.addWidget(title, 1)
        left.addLayout(title_row)
        left.addWidget(label(item.get("reason", ""), "muted"))
        top.addLayout(left, 1)

        if unfinished is not None:
            action = button("继续草稿", "primary")
            action.clicked.connect(lambda _=False, it=item, u=unfinished: on_start(it, u))
        elif item.get("done"):
            action = button("再做一次", "ghost")
            action.clicked.connect(lambda _=False, it=item: on_start(it))
        else:
            action = button("开始", "primary")
            action.clicked.connect(lambda _=False, it=item: on_start(it))
        top.addWidget(action, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(top)

        badges = QHBoxLayout()
        badges.setSpacing(6)
        badges.addWidget(pill(f"{item['minutes']} 分钟", "quiet"))
        if item.get("done"):
            badges.addWidget(pill("已完成", "soft"))
        if unfinished is not None:
            badges.addWidget(pill("有草稿", "soft"))
        badges.addStretch(1)
        outer.addLayout(badges)

        self.item = item
        self.unfinished = unfinished


class TodayPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self.layout = QVBoxLayout(inner)
        self.layout.setContentsMargins(28, 22, 28, 22)
        self.layout.setSpacing(16)
        self.scroll.setWidget(inner)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll)
        self.header = PageHeader("今日", "先完成一个小任务，再决定要不要加练。")
        self.layout.addWidget(self.header)
        self.metrics = QGridLayout()
        self.metrics.setSpacing(12)
        self.metric_exam = Metric("", "距离考试", "")
        self.metric_plan = Metric("", "今日任务", "")
        self.metric_streak = Metric("", "连续练习", "")
        self.metric_due = Metric("", "到期词卡", "")
        self._metric_widgets = (self.metric_exam, self.metric_plan, self.metric_streak, self.metric_due)
        self._metric_columns = 0
        self.layout.addLayout(self.metrics)
        self.continue_card = Card()
        self.layout.addWidget(self.continue_card)
        self.plan_card = Card()
        self.layout.addWidget(self.plan_card)
        self.quick_card = Card()
        self.layout.addWidget(self.quick_card)
        self.layout.addStretch(1)
        self._build_quick()

    def _build_quick(self) -> None:
        header = QHBoxLayout()
        title = label("直接开练", "pageTitle")
        title.setStyleSheet("font-size:16px;")
        header.addWidget(title)
        header.addStretch(1)
        self.quick_card.body.addLayout(header)
        self._quick_grid = QGridLayout()
        self._quick_grid.setSpacing(9)
        self._quick_buttons = []
        self._quick_columns = 0
        for text, kind in (
            ("词汇复习", "vocabulary"),
            ("听力精练", "listening"),
            ("阅读精读", "reading"),
            ("写作训练", "writing"),
            ("翻译对照", "translation"),
        ):
            action = button(text, "secondary")
            action.clicked.connect(lambda _=False, k=kind: self.main.open_practice(k))
            self._quick_buttons.append(action)
        self.quick_card.body.addLayout(self._quick_grid)

    def refresh(self) -> None:
        db = self.main.db
        level = self.main.level
        summary = progress_summary(db, level)
        days = self.main.days_to_exam()
        if days is None:
            exam_text, exam_hint = "未设置", "在设置中填写考试日期"
        elif days > 0:
            exam_text, exam_hint = f"{days} 天", self.main.exam_date
        elif days == 0:
            exam_text, exam_hint = "今天", "按应急模式只做一项"
        else:
            exam_text, exam_hint = "已结束", f"考试日 {self.main.exam_date}"
        self.metric_exam.update(exam_text, exam_hint)
        plan = build_plan(db, level, self.main.daily_minutes)
        done = sum(1 for item in plan if item.get("done"))
        self.metric_plan.update(f"{done}/{len(plan)}", "完成一项即可记为今日练习")
        self.metric_streak.update(f"{summary['streak']} 天", "连续有练习记录")
        self.metric_due.update(str(summary["due_cards"]), f"词库共 {summary['total_cards']} 张")

        self._reflow_metrics()
        self._refresh_continue()
        self._refresh_plan(plan)
        inner = self.scroll.widget()
        if inner is not None:
            inner.setMinimumHeight(self.layout.sizeHint().height())

    def _reflow_metrics(self) -> None:
        vp_width = self.scroll.viewport().width()
        columns = 4 if vp_width >= 850 else 2
        if columns != self._metric_columns:
            for widget in self._metric_widgets:
                self.metrics.removeWidget(widget)
            for index, widget in enumerate(self._metric_widgets):
                self.metrics.addWidget(widget, index // columns, index % columns)
            self._metric_columns = columns
        quick_columns = 5 if vp_width >= 760 else 3
        if quick_columns != self._quick_columns:
            for widget in self._quick_buttons:
                self._quick_grid.removeWidget(widget)
            for index, widget in enumerate(self._quick_buttons):
                self._quick_grid.addWidget(widget, index // quick_columns, index % quick_columns)
            self._quick_columns = quick_columns

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._reflow_metrics()

    def _refresh_continue(self) -> None:
        body = self.continue_card.body
        _clear_layout(body)
        row = QHBoxLayout()
        title = label("继续上次", "pageTitle")
        title.setStyleSheet("font-size:16px;")
        row.addWidget(title)
        row.addStretch(1)
        body.addLayout(row)
        attempt = self.main.db.latest_unfinished()
        if attempt is None:
            body.addWidget(label("没有未完成的练习。可以从下面的今日任务或直接开练开始。", "muted"))
            return
        material = self.main.db.get_material(attempt["material_id"])
        title_text = material["title"] if material else "已移除的材料"
        detail = label(
            f"{KIND_LABELS.get(attempt['kind'], attempt['kind'])} · {attempt['mode']} · 已保存草稿",
            "muted",
        )
        body.addWidget(label(title_text))
        body.addWidget(detail)
        action_row = QHBoxLayout()
        action = button("继续这次练习", "primary")
        action.clicked.connect(
            lambda: self.main.open_material(attempt["kind"], attempt["material_id"], attempt_id=attempt["id"])
        )
        action_row.addWidget(action)
        action_row.addStretch(1)
        body.addLayout(action_row)

    def _refresh_plan(self, plan: list[dict]) -> None:
        body = self.plan_card.body
        _clear_layout(body)
        head = QHBoxLayout()
        title = label("今天必做", "pageTitle")
        title.setStyleSheet("font-size:16px;")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(label(f"按 {self.main.daily_minutes} 分钟预算生成", "muted"))
        body.addLayout(head)
        for item in plan:
            material_id = item.get("material_id") or ""
            unfinished = self.main.db.unfinished_attempt(material_id) if material_id else None
            body.addWidget(PlanRow(item, self._start_plan_item, unfinished=unfinished))
        if not plan:
            body.addWidget(label("暂无可用材料，请到资料库导入。", "muted"))

    def _start_plan_item(self, item: dict, unfinished=None) -> None:
        if item["kind"] == "vocabulary":
            self.main.open_practice("vocabulary")
        elif item["kind"] == "library":
            self.main.go("library")
        elif unfinished is not None:
            self.main.open_material(
                item["kind"],
                item["material_id"],
                attempt_id=unfinished["id"],
                mode=unfinished["mode"],
            )
        else:
            self.main.open_material(item["kind"], item["material_id"], mode=item.get("mode", "assisted"))
