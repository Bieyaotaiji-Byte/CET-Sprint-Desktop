"""Progress page: sample counts, accuracy, activity and next action."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..stats import KIND_LABELS, progress_summary, recent_attempt_lines
from ..scheduler import next_action
from .components import Card, Metric, PageHeader, label, pill


class ActivityChart(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.data = []
        self.setMinimumHeight(150)

    def set_data(self, data: list[dict]) -> None:
        self.data = data
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(8, 8, -8, -24)
        painter.setPen(QPen(QColor("#5D7167")))
        font = QFont(self.font())
        font.setPointSizeF(max(8, self.font().pointSizeF() - 1))
        painter.setFont(font)
        if not self.data or not any(item["count"] for item in self.data):
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignCenter,
                "还没有练习记录，完成一项任务后会显示 14 天趋势",
            )
            return
        maximum = max(1, max(item["count"] for item in self.data))
        bar_width = rect.width() / max(1, len(self.data))
        for index, item in enumerate(self.data):
            height = int((rect.height() - 18) * item["count"] / maximum)
            x = int(rect.left() + index * bar_width + bar_width * 0.2)
            y = rect.bottom() - 18 - height
            color = QColor("#1D5B49") if item["count"] else QColor("#DCE5D9")
            painter.fillRect(x, y, max(3, int(bar_width * 0.6)), max(3, height), color)
            painter.setPen(QPen(QColor("#5D7167")))
            day = item["day"][5:]
            painter.drawText(
                int(rect.left() + index * bar_width),
                rect.bottom() + 2,
                int(bar_width),
                16,
                Qt.AlignmentFlag.AlignHCenter,
                day,
            )
            if item["count"]:
                painter.drawText(
                    int(rect.left() + index * bar_width),
                    max(rect.top(), y - 16),
                    int(bar_width),
                    14,
                    Qt.AlignmentFlag.AlignHCenter,
                    str(item["count"]),
                )


class ProgressPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        self.layout = QVBoxLayout(inner)
        self.layout.setContentsMargins(28, 22, 28, 22)
        self.layout.setSpacing(14)
        self.scroll.setWidget(inner)
        outer.addWidget(self.scroll)
        self.header = PageHeader("进度", "只看可追溯的练习记录；没有数据时不编造趋势。")
        self.layout.addWidget(self.header)
        self.metrics = QGridLayout()
        self.metrics.setSpacing(12)
        self.m_completed = Metric("0", "完成练习", "")
        self.m_independent = Metric("0", "独立作答", "")
        self.m_assisted = Metric("0", "助学练习", "")
        self.m_streak = Metric("0", "连续天数", "")
        self._metric_widgets = (self.m_completed, self.m_independent, self.m_assisted, self.m_streak)
        self._metric_columns = 0
        self.layout.addLayout(self.metrics)
        chart_card = Card()
        chart_card.body.addWidget(label("近 14 天", "pageTitle"))
        self.chart = ActivityChart()
        chart_card.body.addWidget(self.chart)
        self.layout.addWidget(chart_card)
        next_card = Card()
        self.next_label = label("", "pageTitle")
        next_card.body.addWidget(self.next_label)
        self.next_hint = label("", "muted")
        next_card.body.addWidget(self.next_hint)
        self.layout.addWidget(next_card)
        self.tables = QGridLayout()
        self.tables.setSpacing(12)
        kind_card = Card()
        kind_card.body.addWidget(label("分项表现", "pageTitle"))
        self.kind_table = QTableWidget(0, 3)
        self.kind_table.setHorizontalHeaderLabels(["模块", "练习", "正确率 / 自评"])
        self.kind_table.verticalHeader().setVisible(False)
        self.kind_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        kind_card.body.addWidget(self.kind_table)
        recent_card = Card()
        recent_card.body.addWidget(label("最近练习", "pageTitle"))
        self.recent_table = QTableWidget(0, 3)
        self.recent_table.setHorizontalHeaderLabels(["时间", "材料", "结果"])
        self.recent_table.verticalHeader().setVisible(False)
        self.recent_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        recent_card.body.addWidget(self.recent_table)
        self._table_widgets = (kind_card, recent_card)
        self._table_columns = 0
        self.layout.addLayout(self.tables, 1)

    def refresh(self) -> None:
        summary = progress_summary(self.main.db, self.main.level)
        self.m_completed.update(str(summary["completed"]), "已完成并写入本机")
        self.m_independent.update(str(summary["independent"]), "严格/自由模式")
        self.m_assisted.update(str(summary["assisted"]), "使用过提示或调速")
        self.m_streak.update(str(summary["streak"]), "连续有练习记录")
        self.chart.set_data(summary["daily"])
        self._reflow()
        self.next_label.setText("下一项行动")
        self.next_hint.setText(next_action(self.main.db, self.main.level) + f"（{self.main.level}）")
        per_kind = summary["per_kind"]
        rows = []
        for kind, value in per_kind.items():
            if kind in {"listening", "reading"}:
                result = f"{value['accuracy'] * 100:.0f}% · {int(value['score'])}/{int(value['total'])}"
            elif not value["attempts"]:
                result = "—"
            elif value["score"] is None:
                result = "未自评"
            else:
                result = f"自评 {value['score']:.2f}"
            rows.append((KIND_LABELS.get(kind, kind), str(value["attempts"]), result))
        self.kind_table.setRowCount(len(rows))
        for r, values in enumerate(rows):
            for c, value in enumerate(values):
                self.kind_table.setItem(r, c, QTableWidgetItem(value))
        recent = recent_attempt_lines(self.main.db, self.main.level, limit=8)
        self.recent_table.setRowCount(len(recent))
        for r, item in enumerate(recent):
            when = datetime.fromtimestamp(int(item["completed_at"] or 0)).strftime("%m-%d %H:%M")
            values = [when, item["title"], f"{item['kind_label']} {item['result']}"]
            for c, value in enumerate(values):
                self.recent_table.setItem(r, c, QTableWidgetItem(value))
        self.kind_table.resizeColumnsToContents()
        self.recent_table.resizeColumnsToContents()
        if self.recent_table.columnWidth(1) < 180:
            self.recent_table.setColumnWidth(1, 180)
        inner = self.scroll.widget()
        if inner is not None:
            inner.setMinimumHeight(self.layout.sizeHint().height())

    def _reflow(self) -> None:
        width = self.scroll.viewport().width()
        metric_columns = 4 if width >= 850 else 2
        if metric_columns != self._metric_columns:
            for widget in self._metric_widgets:
                self.metrics.removeWidget(widget)
            for index, widget in enumerate(self._metric_widgets):
                self.metrics.addWidget(widget, index // metric_columns, index % metric_columns)
            self._metric_columns = metric_columns
        table_columns = 2 if width >= 900 else 1
        if table_columns != self._table_columns:
            for widget in self._table_widgets:
                self.tables.removeWidget(widget)
            for index, widget in enumerate(self._table_widgets):
                self.tables.addWidget(widget, index // table_columns, index % table_columns)
            self._table_columns = table_columns

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._reflow()
