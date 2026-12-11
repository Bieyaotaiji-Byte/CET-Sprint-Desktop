"""Library page: imports, inventory, backup and restore."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..stats import KIND_LABELS
from .components import Card, PageHeader, button, label, pill


class LibraryPage(QWidget):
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
        self.header = PageHeader("资料", "导入自己的材料；用户文件默认只留在这台电脑。")
        self.layout.addWidget(self.header)
        import_card = Card()
        self.import_grid = QGridLayout()
        self.import_grid.setSpacing(8)
        self.import_buttons = []
        for text, kind in (
            ("导入词表", "vocabulary"),
            ("导入听力包", "listening"),
            ("导入阅读包", "reading"),
            ("导入写作题", "writing"),
            ("导入翻译题", "translation"),
        ):
            action = button(text, "secondary")
            action.clicked.connect(lambda _=False, k=kind: self._import(k))
            self.import_buttons.append(action)
        self._import_columns = 0
        import_card.body.addLayout(self.import_grid)
        import_card.body.addWidget(
            label(
                "词表：UTF-8 CSV/TSV（level,word,gloss_line…）。听力：JSON + 同目录音频。阅读/写译：JSON。"
                "导入失败会指出文件和字段，已保存的练习记录不受影响。",
                "muted",
            )
        )
        self.layout.addWidget(import_card)
        inventory_card = Card()
        title_row = QHBoxLayout()
        title_row.addWidget(label("材料清单", "pageTitle"))
        title_row.addStretch(1)
        self.count = label("", "muted")
        title_row.addWidget(self.count)
        refresh = button("刷新", "secondary")
        refresh.clicked.connect(self.refresh)
        title_row.addWidget(refresh)
        inventory_card.body.addLayout(title_row)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["类型", "级别", "标题", "来源", "许可", "更新时间"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setMinimumHeight(260)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        inventory_card.body.addWidget(self.table)
        self.layout.addWidget(inventory_card, 1)
        backup_card = Card()
        backup_row = QHBoxLayout()
        backup_row.addWidget(label("数据备份", "pageTitle"))
        backup_row.addWidget(label("包含数据库、学习记录与导入音频；不含源材料版权。", "muted"), 1)
        export = button("导出备份", "secondary")
        export.clicked.connect(self._backup)
        backup_row.addWidget(export)
        restore = button("恢复备份", "danger")
        restore.clicked.connect(self._restore)
        backup_row.addWidget(restore)
        backup_card.body.addLayout(backup_row)
        self.data_label = label("", "muted")
        backup_card.body.addWidget(self.data_label)
        self.layout.addWidget(backup_card)

    def _reflow_import(self) -> None:
        columns = 5 if self.scroll.viewport().width() >= 900 else 3
        if columns == self._import_columns:
            return
        for widget in self.import_buttons:
            self.import_grid.removeWidget(widget)
        for index, widget in enumerate(self.import_buttons):
            self.import_grid.addWidget(widget, index // columns, index % columns)
        self._import_columns = columns

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._reflow_import()

    def refresh(self) -> None:
        self._reflow_import()
        self.data_label.setText(f"数据目录：{self.main.data_dir}")
        materials = self.main.db.list_materials()
        self.count.setText(f"{len(materials)} 份材料")
        self.table.setRowCount(len(materials))
        for row_index, row in enumerate(materials):
            values = [
                KIND_LABELS.get(row["kind"], row["kind"]),
                row["level"],
                row["title"],
                row["source"],
                row["license"],
                datetime.fromtimestamp(int(row["updated_at"] or 0)).strftime("%m-%d %H:%M"),
            ]
            for col, value in enumerate(values):
                self.table.setItem(row_index, col, QTableWidgetItem(str(value)))
        self.table.resizeColumnsToContents()
        self.table.setMinimumHeight(260)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)

    def _import(self, kind: str) -> None:
        if kind == "vocabulary":
            self.main.import_vocabulary_file()
        elif kind == "listening":
            self.main.import_listening_file()
        else:
            self.main.import_generic_material(kind)
        self.refresh()

    def _backup(self) -> None:
        default = self.main.data_dir / "backups" / f"cet-sprint-backup-{datetime.now():%Y%m%d-%H%M}.zip"
        path, _ = QFileDialog.getSaveFileName(self, "导出备份", str(default), "Zip 备份 (*.zip)")
        if not path:
            return
        try:
            self.main._flush_active_sessions()
            target = self.main.db.backup(path)
            QMessageBox.information(self, "备份完成", f"已导出：\n{target}\n\n可用「恢复备份」校验并恢复。")
        except Exception as exc:  # noqa: BLE001 - user-facing import boundary
            QMessageBox.warning(self, "备份失败", f"没有完成备份：{exc}")

    def _restore(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择备份", str(self.main.data_dir / "backups"), "Zip 备份 (*.zip)")
        if not path:
            return
        try:
            manifest = self.main.db.inspect_backup(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "备份无效", f"无法读取备份：{exc}")
            return
        answer = QMessageBox.question(
            self,
            "恢复备份",
            "恢复会替换当前数据库；当前数据会另存一份 .before-restore 快照。恢复后需要重启应用。继续吗？\n\n"
            f"备份时间：{datetime.fromtimestamp(int(manifest.get('created_at', 0))):%Y-%m-%d %H:%M}\n"
            f"词卡 {manifest.get('cards', '?')} 张 · 练习 {manifest.get('attempts', '?')} 次",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.main.restore_backup(path)
