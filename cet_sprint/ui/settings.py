"""Settings page: exam date, daily budget, font scale and data location."""
from __future__ import annotations

from PySide6.QtCore import QDate, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from .components import Card, PageHeader, button, label


class SettingsPage(QWidget):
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
        self.header = PageHeader("设置", "修改后立即保存，不需要重启。")
        self.layout.addWidget(self.header)
        exam_card = Card()
        exam_card.body.addWidget(label("考试与计划", "pageTitle"))
        row = QHBoxLayout()
        row.addWidget(label("考试日期"))
        self.exam_date = QDateEdit()
        self.exam_date.setCalendarPopup(True)
        self.exam_date.setDisplayFormat("yyyy-MM-dd")
        self.exam_date.dateChanged.connect(self._save_exam)
        row.addWidget(self.exam_date)
        row.addSpacing(18)
        row.addWidget(label("每天可用分钟"))
        self.minutes = QSpinBox()
        self.minutes.setRange(15, 180)
        self.minutes.setSingleStep(5)
        self.minutes.valueChanged.connect(self._save_minutes)
        row.addWidget(self.minutes)
        row.addStretch(1)
        exam_card.body.addLayout(row)
        exam_card.body.addWidget(
            label(
                "15–20 分钟优先听力与写作（20 分钟补词卡）；60 分钟为词卡+听力+阅读+写作，75 分钟起含翻译。仅作训练估时，非全真模拟。",
                "muted",
            )
        )
        self.layout.addWidget(exam_card)
        look_card = Card()
        look_card.body.addWidget(label("显示", "pageTitle"))
        row2 = QHBoxLayout()
        row2.addWidget(label("字号"))
        self.font_scale = QComboBox()
        self.font_scale.addItems(["小", "标准", "大", "特大"])
        self.font_scale.currentIndexChanged.connect(self._save_font)
        row2.addWidget(self.font_scale)
        row2.addSpacing(18)
        row2.addWidget(label("阅读分栏"))
        self.reading_hint = label("在阅读页拖动分隔条；宽度会按材料记住。", "muted")
        row2.addWidget(self.reading_hint, 1)
        look_card.body.addLayout(row2)
        self.layout.addWidget(look_card)
        data_card = Card()
        data_card.body.addWidget(label("数据", "pageTitle"))
        self.data_label = label("", "muted")
        self.data_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        data_card.body.addWidget(self.data_label)
        self.dual_notice = label("", "muted")
        self.dual_notice.setStyleSheet("color:#8A4F1C;")
        self.dual_notice.hide()
        data_card.body.addWidget(self.dual_notice)
        data_row = QHBoxLayout()
        open_button = button("打开数据目录", "secondary")
        open_button.clicked.connect(self._open_data)
        data_row.addWidget(open_button)
        self.switch_root_button = button("切换至另一数据目录", "secondary")
        self.switch_root_button.clicked.connect(self._switch_root)
        self.switch_root_button.hide()
        data_row.addWidget(self.switch_root_button)
        backup = button("去资料页备份", "secondary")
        backup.clicked.connect(lambda: self.main.go("library"))
        data_row.addWidget(backup)
        data_row.addStretch(1)
        data_card.body.addLayout(data_row)
        data_card.body.addWidget(
            label(
                "所有学习记录、导入材料与草稿默认只保存在本机；应用不联网，也不要求账号。",
                "muted",
            )
        )
        self.layout.addWidget(data_card)
        about = Card()
        about.body.addWidget(label(f"CET Sprint {__version__}", "pageTitle"))
        about.body.addWidget(label("离线四六级训练桌面软件 · Python + PySide6 + SQLite", "muted"))
        about.body.addWidget(label("内置示范材料为原创或明确标注的合成演示，不是考试真题。", "muted"))
        self.layout.addWidget(about)
        self.layout.addStretch(1)

    def refresh(self) -> None:
        self.exam_date.blockSignals(True)
        text = self.main.exam_date
        parsed = QDate.fromString(text, "yyyy-MM-dd")
        self.exam_date.setDate(parsed if parsed.isValid() else QDate.currentDate())
        self.exam_date.blockSignals(False)
        self.minutes.blockSignals(True)
        self.minutes.setValue(self.main.daily_minutes)
        self.minutes.blockSignals(False)
        self.font_scale.blockSignals(True)
        self.font_scale.setCurrentIndex({0.92: 0, 1.0: 1, 1.12: 2, 1.25: 3}.get(self.main.font_scale, 1))
        self.font_scale.blockSignals(False)
        self.data_label.setText(str(self.main.data_dir))
        roots = getattr(self.main, "dual_roots", None)
        if roots is not None:
            canonical, nested = roots
            other = nested if self.main.data_dir == canonical else canonical
            self.dual_notice.setText(
                f"检测到两处数据目录（单层 {canonical} 与双层 {nested}）；"
                f"应用不会自动合并或覆写任意数据库，当前未合并另一目录：{other}。"
            )
            self.dual_notice.show()
            self.switch_root_button.show()
        else:
            self.dual_notice.hide()
            self.switch_root_button.hide()
        inner = self.scroll.widget()
        if inner is not None:
            inner.setMinimumHeight(self.layout.sizeHint().height())

    def _save_exam(self, value: QDate) -> None:
        self.main.set_exam_date(value.toString("yyyy-MM-dd"))

    def _save_minutes(self, value: int) -> None:
        self.main.set_daily_minutes(value)

    def _save_font(self, index: int) -> None:
        self.main.set_font_scale([0.92, 1.0, 1.12, 1.25][index])

    def _open_data(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.main.data_dir)))

    def _switch_root(self) -> None:
        roots = getattr(self.main, "dual_roots", None)
        if roots is None:
            return
        canonical, nested = roots
        target = nested if self.main.data_dir == canonical else canonical
        self.main.switch_data_root(target)
