"""Main window: navigation, global level, exam countdown and shared actions."""
from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME_ZH, __version__
from ..content import ensure_demo_content, import_material
from ..db import Database
from ..paths import app_icon_path, default_data_dir, demo_dir, dual_data_roots, ensure_data_dirs, save_active_data_root
from ..ui.components import label, pill
from ..ui.library import LibraryPage
from ..ui.practice import PracticePage
from ..ui.progress import ProgressPage
from ..ui.review import ReviewPage
from ..ui.settings import SettingsPage
from ..ui.theme import apply_theme
from ..ui.today import TodayPage

DEMO_WORDS = """level\tword\tipa\tgloss_line\tsource\tpdf_page
CET6\tmeticulous\t/məˈtɪkjələs/\t细致的；检查时不放过细节\t自编示范\t
CET6\trevise\t/rɪˈvaɪz/\t修改；温习\t自编示范\t
CET6\tcoherent\t/kəʊˈhɪərənt/\t表述连贯、条理清楚的\t自编示范\t
CET6\toutcome\t/ˈaʊtkʌm/\t行动或过程的结果\t自编示范\t
CET4\tfocus\t/ˈfəʊkəs/\t把注意力集中起来\t自编示范\t
CET4\tlisten\t/ˈlɪsən/\t听；留心听\t自编示范\t
CET4\tprepare\t/prɪˈpeə/\t为某件事做准备\t自编示范\t
CET4\tclear\t/klɪə/\t易于理解的；清楚的\t自编示范\t
"""

NAV = [
    ("today", "今日"),
    ("practice", "练习"),
    ("review", "复习"),
    ("library", "资料"),
    ("progress", "进度"),
    ("settings", "设置"),
]


class MainWindow(QWidget):
    def __init__(self, data_dir: str | Path | None = None):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME_ZH} · CET Sprint {__version__}")
        self.resize(1180, 820)
        icon = app_icon_path()
        if icon.is_file():
            self.setWindowIcon(QIcon(str(icon)))
        dirs = ensure_data_dirs(Path(data_dir) if data_dir else default_data_dir())
        self.data_dir = dirs["root"]
        self.content_dir = dirs["content"]
        self.dual_roots = dual_data_roots(self.data_dir)
        self.db = Database(self.data_dir / "study.sqlite3")
        self.level = self.db.get_setting("level", "CET6") if self.db.get_setting("level", "CET6") in {"CET4", "CET6"} else "CET6"
        self.exam_date = self.db.get_setting("exam_date", "2026-12-12")
        self.daily_minutes = int(self.db.get_setting("daily_minutes", "60"))
        self.font_scale = float(self.db.get_setting("font_scale", "1.0"))
        self._load_demo()
        self._build()
        self._sync_minimum_size()
        self.go("today")

    # ----------------------------------------------------------------- demo
    def _load_demo(self) -> None:
        try:
            ensure_demo_content(self.db, self.content_dir, demo_dir())
        except Exception as exc:  # noqa: BLE001 - demo failure must not block app
            print(f"demo content: {exc}", file=sys.stderr)
        if not self.db.get_setting("demo_seeded", ""):
            try:
                self.db.ingest_cards(DEMO_WORDS)
            except ValueError:
                pass
            self.db.set_setting("demo_seeded", "1")

    # ------------------------------------------------------------------ build
    def _build(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        self.sidebar = sidebar
        sidebar.setFixedWidth(218)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 20, 16, 16)
        side.setSpacing(8)
        brand = label("四六级冲刺", "brand")
        self.brand = brand
        brand.setStyleSheet("font-size:25px;font-weight:700;color:#143E32;")
        side.addWidget(brand)
        side.addWidget(label("CET Sprint · 离线版", "muted"))
        side.addSpacing(10)
        level_row = QHBoxLayout()
        level_row.addWidget(label("备考级别"))
        self.level_combo = QComboBox()
        self.level_combo.addItems(["CET6", "CET4"])
        self.level_combo.setCurrentText(self.level)
        self.level_combo.currentTextChanged.connect(self._level_changed)
        level_row.addWidget(self.level_combo, 1)
        side.addLayout(level_row)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        for index, (page_id, text) in enumerate(NAV, 1):
            btn = QPushButton(text)
            btn.setObjectName("nav")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"Ctrl+{index}")
            btn.clicked.connect(lambda _=False, p=page_id: self.go(p))
            self.nav_group.addButton(btn)
            self.nav_buttons[page_id] = btn
            side.addWidget(btn)
        side.addStretch(1)
        self.countdown = label("", "muted")
        self.countdown.setStyleSheet("background:#DDE8DA;border-radius:10px;padding:9px 10px;")
        side.addWidget(self.countdown)
        side.addWidget(label(f"离线数据 · v{__version__}", "muted"))
        root.addWidget(sidebar)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        content_layout.addWidget(self.stack)
        root.addWidget(content, 1)
        self.pages = {
            "today": TodayPage(self),
            "practice": PracticePage(self),
            "review": ReviewPage(self),
            "library": LibraryPage(self),
            "progress": ProgressPage(self),
            "settings": SettingsPage(self),
        }
        for key, _ in NAV:
            self.stack.addWidget(self.pages[key])
        self._install_shortcuts()
        self._update_countdown()

    def _install_shortcuts(self) -> None:
        from PySide6.QtGui import QKeySequence, QShortcut

        for index, (page_id, _) in enumerate(NAV, 1):
            QShortcut(QKeySequence(f"Ctrl+{index}"), self, activated=lambda p=page_id: self.go(p))

    # ---------------------------------------------------------------- public
    def go(self, page: str) -> None:
        if page not in self.pages:
            return
        self.stack.setCurrentWidget(self.pages[page])
        self.nav_buttons[page].setChecked(True)
        self.pages[page].refresh()

    def open_practice(self, kind: str) -> None:
        self.go("practice")
        self.pages["practice"].open_kind(kind)

    def open_material(
        self,
        kind: str,
        material_id: str,
        attempt_id: str | None = None,
        review: bool = False,
        mode: str = "assisted",
        question_index: int | None = None,
    ) -> None:
        self.go("practice")
        self.pages["practice"].open_material(
            kind,
            material_id,
            attempt_id=attempt_id,
            review=review,
            mode=mode,
            question_index=question_index,
        )

    def days_to_exam(self) -> int | None:
        try:
            target = datetime.strptime(self.exam_date, "%Y-%m-%d").date()
        except ValueError:
            return None
        return (target - date.today()).days

    def _update_countdown(self) -> None:
        days = self.days_to_exam()
        if days is None:
            self.countdown.setText("考试日期未设置")
            self.countdown.setToolTip("可在「设置」中填写考试日期")
        elif days > 0:
            self.countdown.setText(f"距离考试 {days} 天")
            self.countdown.setToolTip(f"{self.level} · {self.exam_date}")
        elif days == 0:
            self.countdown.setText("考试就在今天")
            self.countdown.setToolTip(f"{self.level} · 只做一项应急练习")
        else:
            self.countdown.setText("考试已结束")
            self.countdown.setToolTip(f"{self.level} · {-days} 天前")

    def _level_changed(self, level: str) -> None:
        if level not in {"CET4", "CET6"}:
            return
        self.level = level
        self.db.set_setting("level", level)
        self._update_countdown()
        self.pages["today"].refresh()
        if self.stack.currentWidget() is self.pages["practice"]:
            self.pages["practice"].refresh()
        elif self.stack.currentWidget() is self.pages["review"]:
            self.pages["review"].refresh_vocab()
        elif self.stack.currentWidget() is self.pages["progress"]:
            self.pages["progress"].refresh()

    def set_exam_date(self, value: str) -> None:
        self.exam_date = value
        self.db.set_setting("exam_date", value)
        self._update_countdown()
        self.pages["today"].refresh()

    def set_daily_minutes(self, value: int) -> None:
        self.daily_minutes = int(value)
        self.db.set_setting("daily_minutes", str(self.daily_minutes))
        self.pages["today"].refresh()

    def _sync_minimum_size(self) -> None:
        scale = max(1.0, min(1.35, self.font_scale))
        self.setMinimumSize(int(900 * scale), int(620 * scale))
        if hasattr(self, "sidebar"):
            self.sidebar.setFixedWidth(int(218 * scale))
            self.brand.setStyleSheet(
                f"font-size:{int(25 * scale)}px;font-weight:700;color:#143E32;"
            )

    def set_font_scale(self, value: float) -> None:
        self.font_scale = float(value)
        self.db.set_setting("font_scale", str(value))
        apply_theme(QApplication.instance(), self.font_scale)
        self._sync_minimum_size()
        self.pages["settings"].refresh()

    # ---------------------------------------------------------------- imports
    def import_vocabulary_demo(self) -> None:
        try:
            counts = self.db.ingest_cards(DEMO_WORDS)
        except ValueError as exc:
            QMessageBox.warning(self, "未导入", str(exc))
            return
        self._show_import_result("词表", counts, "词卡")
        self.pages["practice"].panels["vocabulary"].set_feedback(
            f"新增 {counts[0]}，补全 {counts[1]}，重复 {counts[2]}，无效 {counts[3]}。"
        )

    def import_vocabulary_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入词表", "", "词表 (*.tsv *.csv)")
        if not path:
            return
        try:
            file = Path(path)
            if file.stat().st_size > 16 * 1024 * 1024:
                raise ValueError("请选择不超过 16 MB 的分批词表。")
            counts = self.db.ingest_cards(file.read_text(encoding="utf-8-sig"))
        except UnicodeDecodeError:
            QMessageBox.warning(self, "未导入", "未识别词表编码。请另存为 UTF-8 CSV 或 TSV 后重试。")
            return
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "未导入", str(exc))
            return
        self._show_import_result("词表", counts, "词卡")
        self.pages["practice"].panels["vocabulary"].set_feedback(
            f"新增 {counts[0]}，补全 {counts[1]}，重复 {counts[2]}，无效 {counts[3]}。"
        )

    def _show_import_result(self, title: str, counts: tuple[int, int, int, int], unit: str) -> None:
        QMessageBox.information(
            self,
            f"{title}已导入",
            f"新增 {counts[0]}，补全 {counts[1]}，重复 {counts[2]}，无效 {counts[3]}。\n"
            f"已保存的{unit}与复习进度未受影响。",
        )

    def import_listening_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入听力包", "", "JSON (*.json)")
        if not path:
            return
        self._import_path(path, "listening")

    def import_generic_material(self, kind: str) -> None:
        labels = {"reading": "阅读包", "writing": "写作题", "translation": "翻译题"}
        path, _ = QFileDialog.getOpenFileName(self, f"导入{labels.get(kind, '材料')}", "", "JSON (*.json)")
        if not path:
            return
        self._import_path(path, kind)

    def _import_path(self, path: str, kind: str) -> None:
        try:
            material = import_material(self.db, self.content_dir, path, kind)
        except Exception as exc:  # noqa: BLE001 - ContentError plus file errors
            from ..content import ContentError

            if isinstance(exc, ContentError):
                detail = f"\n字段：{exc.field}" if exc.field else ""
                detail += f"\n文件：{exc.path}" if exc.path else ""
                QMessageBox.warning(self, "导入失败", f"{exc}{detail}\n\n已有记录未被修改。")
            else:
                QMessageBox.warning(self, "导入失败", f"{exc}\n\n已有记录未被修改。")
            return
        QMessageBox.information(
            self,
            "导入完成",
            f"《{material['title']}》已登记。\n类型：{material.get('material_type')} · 级别：{material.get('level')}\n"
            "可在对应练习页打开。",
        )
        self.pages["practice"].refresh()
        self.pages["library"].refresh()

    def _flush_active_sessions(self) -> None:
        practice = self.pages["practice"]
        if practice.panels["reading"].material:
            practice.panels["reading"]._save_progress()
        if practice.panels["listening"].session:
            practice.panels["listening"]._save()
        if practice.panels["writing"].session:
            practice.panels["writing"]._save()
        if practice.panels["translation"].session:
            practice.panels["translation"]._save()

    def _reset_active_sessions(self) -> None:
        practice = self.pages["practice"]
        for key in ("listening", "reading", "writing", "translation"):
            practice.panels[key].reset_session()

    def switch_data_root(self, target: Path) -> bool:
        import sqlite3

        target = Path(target)
        if target == self.data_dir:
            return True
        roots = dual_data_roots(self.data_dir) or dual_data_roots(target)
        new_db: Database | None = None
        try:
            dirs = ensure_data_dirs(target)
            new_db = Database(dirs["root"] / "study.sqlite3")
            new_db.conn.execute("BEGIN IMMEDIATE")
            new_db.conn.rollback()
        except (OSError, sqlite3.Error) as exc:
            if new_db is not None:
                new_db.close()
            QMessageBox.warning(
                self,
                "切换数据目录失败",
                f"无法打开或写入目标数据目录：\n{target}\n\n原因：{exc}\n\n已保留当前数据目录与未交卷草稿。",
            )
            return False

        try:
            self._flush_active_sessions()
        except (OSError, sqlite3.Error) as exc:
            new_db.close()
            QMessageBox.warning(
                self,
                "保存当前草稿失败",
                f"切换前无法保存当前未交卷草稿：\n{exc}\n\n已取消切换并保留当前数据目录与会话。",
            )
            return False

        if roots is not None:
            canonical, nested = roots
            choice = "nested" if target == nested else "canonical"
            try:
                save_active_data_root(canonical, choice)
            except OSError as exc:
                new_db.close()
                QMessageBox.warning(
                    self,
                    "保存数据目录选择失败",
                    f"无法保存目录选择记录：\n{canonical}\n\n原因：{exc}\n\n已保留当前数据目录与未交卷草稿。",
                )
                return False

        self._reset_active_sessions()
        old_db = self.db
        self.db = new_db
        self.data_dir = dirs["root"]
        self.content_dir = dirs["content"]
        self.dual_roots = dual_data_roots(self.data_dir)
        old_db.close()

        self.level = self.db.get_setting("level", "CET6") if self.db.get_setting("level", "CET6") in {"CET4", "CET6"} else "CET6"
        self.exam_date = self.db.get_setting("exam_date", "2026-12-12")
        self.daily_minutes = int(self.db.get_setting("daily_minutes", "60"))
        self.font_scale = float(self.db.get_setting("font_scale", "1.0"))
        self.level_combo.blockSignals(True)
        self.level_combo.setCurrentText(self.level)
        self.level_combo.blockSignals(False)
        for page in self.pages.values():
            if hasattr(page, "refresh"):
                page.refresh()
        return True
    def restore_backup(self, path: str) -> None:
        warnings: list[str] = []
        try:
            self.db.close()
            Database.restore_backup(path, self.data_dir, warnings=warnings)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(
                self,
                "恢复失败",
                f"恢复未完成：{exc}\n\n已保留原数据库、现有音频文件与 .before-restore 快照（若已生成）。",
            )
            self.db = Database(self.data_dir / "study.sqlite3")
            return
        if warnings:
            detail = "\n".join(f"• {item}" for item in warnings[:8])
            if len(warnings) > 8:
                detail += f"\n……另有 {len(warnings) - 8} 项"
            QMessageBox.warning(
                self,
                "恢复完成（部分音频未恢复）",
                "数据库、进度、设置与草稿已恢复，但以下听力材料未找到唯一且可证实匹配的音频，"
                "未绑定旧路径或猜测音频：\n\n"
                f"{detail}\n\n"
                "可重新导入对应听力包。应用将重新启动。",
            )
        else:
            QMessageBox.information(self, "恢复完成", "备份已替换当前数据。应用将重新启动。")
        from PySide6.QtCore import QProcess

        QProcess.startDetached(sys.executable, sys.argv)
        QApplication.quit()

    # ------------------------------------------------------------------ close
    def closeEvent(self, event) -> None:  # noqa: N802
        practice = self.pages["practice"]
        listening = practice.panels["listening"]
        reading = practice.panels["reading"]
        writing = practice.panels["writing"]
        translation = practice.panels["translation"]
        try:
            if reading.material:
                reading._save_progress()
            if listening.session:
                listening._save()
            if writing.session:
                writing._save()
            if translation.session:
                translation._save()
        finally:
            try:
                # Stop reading autosave and scroll callbacks before closing SQLite.
                reading.reset_session()
            finally:
                try:
                    # Late media notifications must not access a closed database.
                    listening.reset_session()
                finally:
                    try:
                        # Stop writing autosave and elapsed timers before closing SQLite.
                        writing.reset_session()
                    finally:
                        try:
                            # Stop translation autosave and elapsed timers before closing SQLite.
                            translation.reset_session()
                        finally:
                            self.db.close()
        super().closeEvent(event)
