"""SQLite persistence, schema migration and backup for CET Sprint.

The module keeps the legacy ``cards``/``reviews`` tables from the first
prototype and adds the material/session tables used by the full desktop app.
Migrations are additive and idempotent: an existing user database is never
recreated and old review history is never rewritten.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterable

import fsrs


SCHEMA_VERSION = 2
RATINGS = {"again": 600, "hard": 86400, "good": 259200, "easy": 604800}
FSRS_RATINGS = {
    "again": fsrs.Rating.Again,
    "hard": fsrs.Rating.Hard,
    "good": fsrs.Rating.Good,
    "easy": fsrs.Rating.Easy,
}
EARLY_PRACTICE_MODE = "vocab_early"

CARD_COLUMNS = {
    "created_at": "INTEGER NOT NULL DEFAULT 0",
    "updated_at": "INTEGER NOT NULL DEFAULT 0",
    "sentence": "TEXT NOT NULL DEFAULT ''",
    "material_id": "TEXT NOT NULL DEFAULT ''",
    "listening_ok": "INTEGER NOT NULL DEFAULT 0",
    "listening_bad": "INTEGER NOT NULL DEFAULT 0",
    "fsrs_state_json": "TEXT NOT NULL DEFAULT ''",
    "fsrs_replay_status": "TEXT NOT NULL DEFAULT ''",
}
REVIEW_COLUMNS = {
    "mode": "TEXT NOT NULL DEFAULT 'vocab'",
    "elapsed_ms": "INTEGER NOT NULL DEFAULT 0",
}


def _now() -> int:
    return int(time.time())


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.last_fsrs_replay_status: str = ""
        self.last_rate_preserved_due: bool = False
        self.migrate()

    # ---------------------------------------------------------------- schema
    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _columns(self, table: str) -> set[str]:
        rows = self.conn.execute(f"PRAGMA table_info({table})").fetchall()
        return {row["name"] for row in rows}

    def _ensure_table(self, table: str, ddl: str, extra_columns: dict[str, str]) -> None:
        self.conn.execute(ddl)
        existing = self._columns(table)
        for name, definition in extra_columns.items():
            if name not in existing:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")

    def migrate(self) -> None:
        with self.conn:
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            self._ensure_table(
                "cards",
                """CREATE TABLE IF NOT EXISTS cards(
                    id INTEGER PRIMARY KEY, level TEXT NOT NULL, word TEXT NOT NULL,
                    norm TEXT NOT NULL, ipa TEXT NOT NULL DEFAULT '',
                    gloss TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
                    page INTEGER, due INTEGER NOT NULL DEFAULT 0,
                    lapses INTEGER NOT NULL DEFAULT 0,
                    active_miss INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(level,norm))""",
                CARD_COLUMNS,
            )
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_cards_due ON cards(level,due,id)")
            self._ensure_table(
                "reviews",
                """CREATE TABLE IF NOT EXISTS reviews(
                    id INTEGER PRIMARY KEY, card_id INTEGER NOT NULL REFERENCES cards(id),
                    reviewed INTEGER NOT NULL, rating TEXT NOT NULL,
                    due INTEGER NOT NULL)""",
                REVIEW_COLUMNS,
            )
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS materials(
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, level TEXT NOT NULL,
                    title TEXT NOT NULL, source TEXT NOT NULL DEFAULT '',
                    license TEXT NOT NULL DEFAULT '', revision TEXT NOT NULL DEFAULT '',
                    content_hash TEXT NOT NULL DEFAULT '', path TEXT NOT NULL DEFAULT '',
                    audio_path TEXT NOT NULL DEFAULT '', duration_ms INTEGER NOT NULL DEFAULT 0,
                    meta_json TEXT NOT NULL DEFAULT '{}', content_json TEXT NOT NULL DEFAULT '{}',
                    created_at INTEGER NOT NULL DEFAULT 0, updated_at INTEGER NOT NULL DEFAULT 0)"""
            )
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS questions(
                    id TEXT PRIMARY KEY,
                    material_id TEXT NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
                    ordinal INTEGER NOT NULL, qtype TEXT NOT NULL DEFAULT 'choice',
                    prompt TEXT NOT NULL, choices_json TEXT NOT NULL DEFAULT '[]',
                    answer_index INTEGER NOT NULL, explanation TEXT NOT NULL DEFAULT '',
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    annotations_json TEXT NOT NULL DEFAULT '[]')"""
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_questions_material ON questions(material_id,ordinal)"
            )
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS attempts(
                    id TEXT PRIMARY KEY, material_id TEXT NOT NULL, kind TEXT NOT NULL,
                    mode TEXT NOT NULL, level TEXT NOT NULL, status TEXT NOT NULL,
                    started_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
                    completed_at INTEGER, score REAL, total INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    assistance_json TEXT NOT NULL DEFAULT '{}',
                    draft_json TEXT NOT NULL DEFAULT '{}',
                    content_revision TEXT NOT NULL DEFAULT '',
                    legacy INTEGER NOT NULL DEFAULT 0)"""
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_attempts_material ON attempts(material_id,status,updated_at)"
            )
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS attempt_answers(
                    attempt_id TEXT NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
                    question_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
                    choice INTEGER, correct INTEGER, flagged INTEGER NOT NULL DEFAULT 0,
                    elapsed_ms INTEGER NOT NULL DEFAULT 0,
                    error_cause TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(attempt_id,question_id))"""
            )
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS events(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    attempt_id TEXT NOT NULL, kind TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}', at INTEGER NOT NULL)"""
            )
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS plans(
                    day TEXT PRIMARY KEY, generated_at INTEGER NOT NULL,
                    items_json TEXT NOT NULL, completed_json TEXT NOT NULL DEFAULT '[]')"""
            )
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS reading_progress(
                    material_id TEXT PRIMARY KEY, last_question INTEGER NOT NULL DEFAULT 0,
                    splitter_pos INTEGER NOT NULL DEFAULT 550,
                    scroll_value INTEGER NOT NULL DEFAULT 0,
                    single_view INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0)"""
            )
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS exposures(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, material_id TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'seen', at INTEGER NOT NULL)"""
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_exposures_material ON exposures(material_id,at)"
            )
            # v2.0.0 stored the license kind ("original"/"imported") in
            # materials.kind. Normalise older rows to the material type.
            self.conn.execute(
                """UPDATE materials SET kind=json_extract(content_json,'$.material_type')
                   WHERE kind IN ('original','imported')
                   AND json_extract(content_json,'$.material_type') IN
                       ('listening','reading','writing','translation')"""
            )
            self._set_meta("schema_version", str(SCHEMA_VERSION))
        self._migrate_legacy_listening()

    def _set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    def get_meta(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    @staticmethod
    def _open_readonly(path: Path) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
        except sqlite3.Error:
            conn = sqlite3.connect(str(path))
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_legacy_material(self, deck: str, ts: int) -> str:
        existing = self.conn.execute(
            "SELECT id FROM materials WHERE content_hash=? AND kind='listening' LIMIT 1",
            (deck,),
        ).fetchone()
        if existing:
            return str(existing["id"])
        material_id = f"legacy-deck-{deck[:12]}"
        if not self.conn.execute("SELECT 1 FROM materials WHERE id=?", (material_id,)).fetchone():
            self.conn.execute(
                """INSERT INTO materials(id,kind,level,title,source,license,revision,
                   content_hash,content_json,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    material_id,
                    "listening",
                    "CET6",
                    "旧版听力记录",
                    "旧版 listening.sqlite3",
                    "本地历史数据",
                    "legacy",
                    deck,
                    json.dumps({"schema": 1, "legacy": True}, ensure_ascii=False),
                    ts,
                    ts,
                ),
            )
        return material_id

    def _migrate_legacy_listening(self) -> None:
        attempts_done = self.get_meta("legacy_listening_migrated") == "1"
        drafts_done = self.get_meta("legacy_listening_drafts_migrated") == "1"
        if attempts_done and drafts_done:
            return
        legacy = self.path.parent / "listening.sqlite3"
        if not legacy.is_file() or legacy.resolve() == self.path.resolve():
            return
        try:
            old = self._open_readonly(legacy)
            tables = {
                row["name"]
                for row in old.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            attempt_rows = (
                old.execute("SELECT id,deck,completed,correct,total,wrong FROM listening_attempts").fetchall()
                if "listening_attempts" in tables
                else []
            )
            draft_rows = (
                old.execute("SELECT deck,choices,position,updated FROM listening_drafts").fetchall()
                if "listening_drafts" in tables
                else []
            )
            old.close()
        except sqlite3.Error:
            return
        with self.conn:
            for row in attempt_rows:
                attempt_id = f"legacy:{row['id']}"
                if self.conn.execute("SELECT 1 FROM attempts WHERE id=?", (attempt_id,)).fetchone():
                    continue
                deck = str(row["deck"])
                completed = int(row["completed"] or 0)
                material_id = self._ensure_legacy_material(deck, completed)
                try:
                    wrong = json.loads(row["wrong"] or "[]")
                except (TypeError, ValueError):
                    wrong = []
                self.conn.execute(
                    """INSERT INTO attempts(id,material_id,kind,mode,level,status,started_at,
                       updated_at,completed_at,score,total,duration_ms,assistance_json,
                       draft_json,content_revision,legacy)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        attempt_id,
                        material_id,
                        "listening",
                        "legacy",
                        "CET6",
                        "completed",
                        completed,
                        completed,
                        completed,
                        float(row["correct"]),
                        int(row["total"]),
                        0,
                        "{}",
                        json.dumps({"wrong_questions": wrong}, ensure_ascii=False),
                        "legacy",
                        1,
                    ),
                )
            for row in draft_rows:
                deck = str(row["deck"])
                attempt_id = f"legacy-draft:{deck}"
                if self.conn.execute("SELECT 1 FROM attempts WHERE id=?", (attempt_id,)).fetchone():
                    continue
                try:
                    raw_choices = json.loads(row["choices"] or "{}")
                except (TypeError, ValueError):
                    raw_choices = {}
                clean_choices: dict[str, int] = {}
                if isinstance(raw_choices, dict):
                    for key, value in raw_choices.items():
                        try:
                            q_idx = int(key)
                            c_idx = int(value)
                        except (TypeError, ValueError):
                            continue
                        if q_idx >= 0 and c_idx >= 0:
                            clean_choices[str(q_idx)] = c_idx
                position = max(0, int(row["position"] or 0))
                if not clean_choices and position <= 0:
                    continue
                updated = int(row["updated"] or 0) or _now()
                material_id = self._ensure_legacy_material(deck, updated)
                existing_draft = self.conn.execute(
                    """SELECT id, updated_at, legacy FROM attempts
                       WHERE material_id=? AND status='in_progress'
                       ORDER BY updated_at DESC, rowid DESC LIMIT 1""",
                    (material_id,),
                ).fetchone()
                if existing_draft is not None and (
                    not existing_draft["legacy"] or int(existing_draft["updated_at"] or 0) >= updated
                ):
                    continue
                draft_payload = {
                    "answers": clean_choices,
                    "position_ms": position,
                    "text": "",
                    "current_index": 0,
                }
                assistance_payload = {"mode": "assisted", "legacy_deck": deck}
                self.conn.execute(
                    """INSERT INTO attempts(id,material_id,kind,mode,level,status,started_at,
                       updated_at,completed_at,score,total,duration_ms,assistance_json,
                       draft_json,content_revision,legacy)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        attempt_id,
                        material_id,
                        "listening",
                        "assisted",
                        "CET6",
                        "in_progress",
                        updated,
                        updated,
                        None,
                        None,
                        len(clean_choices),
                        0,
                        json.dumps(assistance_payload, ensure_ascii=False),
                        json.dumps(draft_payload, ensure_ascii=False),
                        "legacy",
                        1,
                    ),
                )
            self._set_meta("legacy_listening_migrated", "1")
            self._set_meta("legacy_listening_drafts_migrated", "1")

    # -------------------------------------------------------------- vocabulary
    def ingest_cards(self, data: str) -> tuple[int, int, int, int]:
        import csv
        import io
        import re

        word_pattern = re.compile(r"[A-Za-z][A-Za-z.'’ -]{0,79}\Z")
        data = data.lstrip("\ufeff")
        lines = data.splitlines()
        first = lines[0] if lines else ""
        rows = csv.DictReader(io.StringIO(data), delimiter="\t" if "\t" in first else ",")
        headers = [name.strip() for name in (rows.fieldnames or [])]
        if not {"level", "word"} <= set(headers):
            raise ValueError("表格需要 level 和 word 两列；支持 UTF-8 TSV / CSV。")
        if len(headers) != len(set(headers)):
            raise ValueError("词表含同名列，请检查表头。")
        rows.fieldnames = headers
        new = updated = duplicate = bad = 0
        now = _now()

        def val(row: dict[str, str], key: str) -> str:
            return (row.get(key) or "").strip()

        with self.conn:
            for row in rows:
                level = val(row, "level").upper()
                word = " ".join(val(row, "word").split())
                raw_page = val(row, "pdf_page")
                if (
                    level not in {"CET4", "CET6"}
                    or not word_pattern.fullmatch(word)
                    or (raw_page and not re.fullmatch(r"[1-9][0-9]{0,6}", raw_page))
                ):
                    bad += 1
                    continue
                norm = word.replace("’", "'").casefold()
                ipa = val(row, "ipa")[:180]
                gloss = (val(row, "gloss_line") or val(row, "gloss"))[:2000]
                source = val(row, "source")[:250]
                sentence = (val(row, "sentence") or val(row, "原句"))[:600]
                material_id = val(row, "material_id")[:120]
                page = int(raw_page) if raw_page else None
                old = self.conn.execute(
                    "SELECT id,gloss,ipa,source,page,sentence,material_id FROM cards WHERE level=? AND norm=?",
                    (level, norm),
                ).fetchone()
                if old is None:
                    self.conn.execute(
                        """INSERT INTO cards(level,word,norm,ipa,gloss,source,page,created_at,
                           updated_at,sentence,material_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        (level, word, norm, ipa, gloss, source, page, now, now, sentence, material_id),
                    )
                    new += 1
                elif not old["gloss"] and gloss:
                    saved_source, saved_page = old["source"], old["page"]
                    if not saved_source and saved_page is None:
                        saved_source, saved_page = source, page
                    elif saved_source and saved_source == source and saved_page is None:
                        saved_page = page
                    self.conn.execute(
                        """UPDATE cards SET ipa=?,gloss=?,source=?,page=?,sentence=?,material_id=?,
                           updated_at=? WHERE id=?""",
                        (
                            old["ipa"] or ipa,
                            gloss,
                            saved_source,
                            saved_page,
                            old["sentence"] or sentence,
                            old["material_id"] or material_id,
                            now,
                            old["id"],
                        ),
                    )
                    updated += 1
                else:
                    duplicate += 1
        return new, updated, duplicate, bad

    def cards(self, level: str, now: int | None = None, mistakes: bool = False) -> list[sqlite3.Row]:
        now = _now() if now is None else now
        clause = "active_miss=1" if mistakes else "due<=?"
        values: tuple[Any, ...] = (level,) if mistakes else (level, now)
        return self.conn.execute(
            f"SELECT * FROM cards WHERE level=? AND {clause} ORDER BY due,id", values
        ).fetchall()

    def card(self, card_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM cards WHERE id=?", (card_id,)).fetchone()

    @staticmethod
    def _utc_from_epoch(ts: int) -> datetime:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc)

    def _load_or_replay_fsrs_card(
        self,
        card_id: int,
        row: sqlite3.Row,
        now: int,
    ) -> tuple[fsrs.Card, str]:
        """Return (fsrs.Card, replay_status) without mutating historical reviews."""
        raw_state = (row["fsrs_state_json"] or "").strip()
        if raw_state:
            try:
                loaded = fsrs.Card.from_dict(json.loads(raw_state))
                return loaded, (row["fsrs_replay_status"] or "active")
            except (ValueError, TypeError, KeyError):
                return fsrs.Card(card_id=card_id), "fallback_corrupt_state"

        history = self.conn.execute(
            """SELECT id, reviewed, rating FROM reviews
               WHERE card_id=? AND COALESCE(mode, '') != ?
               ORDER BY reviewed ASC, id ASC""",
            (card_id, EARLY_PRACTICE_MODE),
        ).fetchall()
        if not history:
            return fsrs.Card(card_id=card_id), "fresh"

        replay_scheduler = fsrs.Scheduler(enable_fuzzing=False)
        card = fsrs.Card(card_id=card_id)
        for item in history:
            hist_rating = item["rating"]
            hist_ts = item["reviewed"]
            if (
                hist_rating not in FSRS_RATINGS
                or type(hist_ts) is not int
                or hist_ts <= 0
                or hist_ts > now
            ):
                return fsrs.Card(card_id=card_id), "fallback_invalid_history"
            try:
                card, _ = replay_scheduler.review_card(
                    card, FSRS_RATINGS[hist_rating], self._utc_from_epoch(hist_ts)
                )
            except (ValueError, TypeError, OverflowError):
                return fsrs.Card(card_id=card_id), "fallback_invalid_history"
        return card, "replayed"

    def rate_card(
        self,
        card_id: int,
        rating: str,
        now: int | None = None,
        mode: str = "vocab",
        elapsed_ms: int = 0,
        *,
        enable_fuzzing: bool = False,
        preserve_future_due: bool = False,
    ) -> int:
        if rating not in FSRS_RATINGS:
            raise ValueError("未知复习评分")
        now = _now() if now is None else int(now)
        import uuid

        savepoint = f"rate_card_{uuid.uuid4().hex[:12]}"
        started_tx = not self.conn.in_transaction
        if started_tx:
            self.conn.execute("BEGIN IMMEDIATE")
        else:
            self.conn.execute(f"SAVEPOINT {savepoint}")
        try:
            row = self.conn.execute(
                "SELECT id, due, active_miss, fsrs_state_json, fsrs_replay_status FROM cards WHERE id=?",
                (card_id,),
            ).fetchone()
            if row is None:
                raise ValueError("词卡不存在")
            old_due = int(row["due"] or 0)
            miss = 1 if rating == "again" else (0 if rating in {"good", "easy"} else row["active_miss"])
            if preserve_future_due and old_due > now:
                due = old_due
                state_json = row["fsrs_state_json"] or ""
                replay_status = row["fsrs_replay_status"] or ""
                preserved = True
                review_mode = EARLY_PRACTICE_MODE
            else:
                card, replay_status = self._load_or_replay_fsrs_card(card_id, row, now)
                scheduler = fsrs.Scheduler(enable_fuzzing=enable_fuzzing)
                next_card, _ = scheduler.review_card(
                    card, FSRS_RATINGS[rating], self._utc_from_epoch(now)
                )
                due = int(next_card.due.timestamp())
                state_json = json.dumps(next_card.to_dict(), ensure_ascii=False, separators=(",", ":"))
                preserved = False
                review_mode = mode
            self.conn.execute(
                """UPDATE cards SET due=?, lapses=lapses+?, active_miss=?, updated_at=?,
                   fsrs_state_json=?, fsrs_replay_status=? WHERE id=?""",
                (due, int(rating == "again"), miss, now, state_json, replay_status, card_id),
            )
            self.conn.execute(
                "INSERT INTO reviews(card_id,reviewed,rating,due,mode,elapsed_ms) VALUES(?,?,?,?,?,?)",
                (card_id, now, rating, due, review_mode, int(elapsed_ms)),
            )
            if started_tx:
                self.conn.execute("COMMIT")
            else:
                self.conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        except BaseException:
            if self.conn.in_transaction:
                if started_tx:
                    self.conn.execute("ROLLBACK")
                else:
                    self.conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    self.conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise
        self.last_fsrs_replay_status = replay_status
        self.last_rate_preserved_due = preserved
        return due

    def vocabulary_stats(self, level: str) -> dict[str, int]:
        total = self.conn.execute("SELECT COUNT(*) c FROM cards WHERE level=?", (level,)).fetchone()["c"]
        due = self.conn.execute(
            "SELECT COUNT(*) c FROM cards WHERE level=? AND due<=?", (level, _now())
        ).fetchone()["c"]
        misses = self.conn.execute(
            "SELECT COUNT(*) c FROM cards WHERE level=? AND active_miss=1", (level,)
        ).fetchone()["c"]
        reviews = self.conn.execute("SELECT COUNT(*) c FROM reviews").fetchone()["c"]
        return {"total": total, "due": due, "misses": misses, "reviews": reviews}

    def log_count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]

    # --------------------------------------------------------------- materials
    def upsert_material(self, material: dict[str, Any]) -> None:
        now = _now()
        material_id = material["id"]
        material_kind = material.get("material_type") or material["kind"]
        existing = self.conn.execute(
            "SELECT created_at FROM materials WHERE id=?", (material_id,)
        ).fetchone()
        created = existing["created_at"] if existing else now
        with self.conn:
            self.conn.execute(
                """INSERT INTO materials(id,kind,level,title,source,license,revision,content_hash,
                   path,audio_path,duration_ms,meta_json,content_json,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET kind=excluded.kind,level=excluded.level,
                   title=excluded.title,source=excluded.source,license=excluded.license,
                   revision=excluded.revision,content_hash=excluded.content_hash,path=excluded.path,
                   audio_path=excluded.audio_path,duration_ms=excluded.duration_ms,
                   meta_json=excluded.meta_json,content_json=excluded.content_json,
                   updated_at=excluded.updated_at""",
                (
                    material_id,
                    material_kind,
                    material["level"],
                    material["title"],
                    material.get("source", ""),
                    material.get("license", ""),
                    material.get("revision", ""),
                    material.get("content_hash", ""),
                    material.get("path", ""),
                    material.get("audio_path", ""),
                    int(material.get("duration_ms", 0)),
                    json.dumps(material.get("meta", {}), ensure_ascii=False),
                    json.dumps({k: v for k, v in material.items() if k not in {"meta"}}, ensure_ascii=False),
                    created,
                    now,
                ),
            )
            self.conn.execute("DELETE FROM questions WHERE material_id=?", (material_id,))
            for ordinal, question in enumerate(material.get("questions", [])):
                question_key = f"{material_id}:{question.get('id') or f'q{ordinal + 1}'}"
                self.conn.execute(
                    """INSERT INTO questions(id,material_id,ordinal,qtype,prompt,choices_json,
                       answer_index,explanation,evidence_json,annotations_json)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (
                        question_key,
                        material_id,
                        ordinal,
                        question.get("type", "choice"),
                        question.get("prompt", ""),
                        json.dumps(question.get("choices", []), ensure_ascii=False),
                        int(question.get("correct", -1)),
                        question.get("explanation", ""),
                        json.dumps(question.get("evidence", []), ensure_ascii=False),
                        json.dumps(question.get("hints", []), ensure_ascii=False),
                    ),
                )

    def get_material(self, material_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM materials WHERE id=?", (material_id,)).fetchone()

    def material_content(self, material_id: str) -> dict[str, Any]:
        row = self.get_material(material_id)
        if row is None:
            raise KeyError(material_id)
        return json.loads(row["content_json"] or "{}")

    def list_materials(self, kind: str | None = None, level: str | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM materials"
        clauses, values = [], []
        if kind:
            clauses.append("kind=?")
            values.append(kind)
        if level:
            clauses.append("level=?")
            values.append(level)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY kind,level,updated_at DESC"
        return self.conn.execute(sql, tuple(values)).fetchall()

    def delete_material(self, material_id: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM materials WHERE id=?", (material_id,))

    def record_exposure(self, material_id: str, kind: str = "seen", at: int | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO exposures(material_id,kind,at) VALUES(?,?,?)",
                (material_id, kind, _now() if at is None else at),
            )

    def exposure_count(self, material_id: str) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) c FROM exposures WHERE material_id=?", (material_id,)
        ).fetchone()["c"]

    # ---------------------------------------------------------------- attempts
    def create_attempt(
        self,
        material_id: str,
        kind: str,
        mode: str,
        level: str,
        total: int,
        revision: str = "",
        assistance: dict[str, Any] | None = None,
        attempt_id: str | None = None,
    ) -> str:
        import uuid

        attempt_id = attempt_id or uuid.uuid4().hex
        now = _now()
        with self.conn:
            self.conn.execute(
                """INSERT INTO attempts(id,material_id,kind,mode,level,status,started_at,
                   updated_at,total,assistance_json,draft_json,content_revision)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    attempt_id,
                    material_id,
                    kind,
                    mode,
                    level,
                    "in_progress",
                    now,
                    now,
                    total,
                    json.dumps(assistance or {}, ensure_ascii=False),
                    "{}",
                    revision,
                ),
            )
        return attempt_id

    def get_attempt(self, attempt_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()

    def get_attempt_for_material(
        self,
        attempt_id: str,
        material_id: str,
        kind: str | None = None,
        *,
        status: str | None = None,
    ) -> sqlite3.Row:
        row = self.get_attempt(attempt_id)
        if row is None:
            raise ValueError("答题会话不存在")
        if row["material_id"] != material_id:
            raise ValueError("会话与当前材料不匹配")
        if kind is not None and row["kind"] != kind:
            raise ValueError("会话类型与当前材料不匹配")
        if status is not None and row["status"] != status:
            raise ValueError("答题会话状态不符合要求")
        return row

    def unfinished_attempt(self, material_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            """SELECT * FROM attempts WHERE material_id=? AND status='in_progress'
               ORDER BY updated_at DESC LIMIT 1""",
            (material_id,),
        ).fetchone()

    def latest_unfinished(self) -> sqlite3.Row | None:
        return self.conn.execute(
            """SELECT * FROM attempts WHERE status='in_progress'
               ORDER BY updated_at DESC LIMIT 1""",
        ).fetchone()

    def latest_completed_attempt(self, material_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            """SELECT * FROM attempts WHERE material_id=? AND status='completed'
               ORDER BY completed_at DESC LIMIT 1""",
            (material_id,),
        ).fetchone()

    def save_draft(
        self,
        attempt_id: str,
        draft: dict[str, Any],
        assistance: dict[str, Any] | None = None,
        elapsed_ms: int = 0,
        material_id: str | None = None,
    ) -> None:
        with self.conn:
            if material_id is not None:
                row = self.conn.execute(
                    "SELECT material_id FROM attempts WHERE id=?", (attempt_id,)
                ).fetchone()
                if row is not None and row["material_id"] != material_id:
                    raise ValueError("会话与当前材料不匹配")
            self.conn.execute(
                """UPDATE attempts SET draft_json=?, updated_at=?, duration_ms=?,
                   assistance_json=COALESCE(?,assistance_json) WHERE id=? AND status='in_progress'""",
                (
                    json.dumps(draft, ensure_ascii=False),
                    _now(),
                    int(elapsed_ms),
                    json.dumps(assistance, ensure_ascii=False) if assistance is not None else None,
                    attempt_id,
                ),
            )

    def restart_unfinished_attempt(
        self,
        material_id: str,
        kind: str,
        mode: str,
        level: str,
        total: int,
        revision: str = "",
        assistance: dict[str, Any] | None = None,
        attempt_id: str | None = None,
    ) -> str:
        """Atomically replace unfinished draft(s) for one material with a fresh attempt.

        Preserves completed attempts, attempt_answers, and drafts of all other materials.
        Rejects a cross-material or already-completed attempt_id before mutating any row.
        """
        import uuid

        new_attempt_id = uuid.uuid4().hex
        savepoint = f"restart_attempt_{uuid.uuid4().hex[:12]}"
        now = _now()
        started_tx = not self.conn.in_transaction
        if started_tx:
            self.conn.execute("BEGIN IMMEDIATE")
        else:
            self.conn.execute(f"SAVEPOINT {savepoint}")
        try:
            if attempt_id is not None:
                row = self.conn.execute(
                    "SELECT id, material_id, status FROM attempts WHERE id=?",
                    (attempt_id,),
                ).fetchone()
                if row is None:
                    raise ValueError("答题会话不存在")
                if row["material_id"] != material_id:
                    raise ValueError("会话与当前材料不匹配")
                if row["status"] != "in_progress":
                    raise ValueError("只能重做未交卷的练习")
            self.conn.execute(
                """DELETE FROM events
                   WHERE attempt_id IN (
                       SELECT id FROM attempts WHERE material_id=? AND status='in_progress'
                   )""",
                (material_id,),
            )
            self.conn.execute(
                "DELETE FROM attempts WHERE material_id=? AND status='in_progress'",
                (material_id,),
            )
            self.conn.execute(
                """INSERT INTO attempts(id,material_id,kind,mode,level,status,started_at,
                   updated_at,total,assistance_json,draft_json,content_revision)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    new_attempt_id,
                    material_id,
                    kind,
                    mode,
                    level,
                    "in_progress",
                    now,
                    now,
                    total,
                    json.dumps(assistance if assistance is not None else {"mode": mode}, ensure_ascii=False),
                    "{}",
                    revision,
                ),
            )
            if started_tx:
                self.conn.execute("COMMIT")
            else:
                self.conn.execute(f"RELEASE SAVEPOINT {savepoint}")
        except BaseException:
            if self.conn.in_transaction:
                if started_tx:
                    self.conn.execute("ROLLBACK")
                else:
                    self.conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    self.conn.execute(f"RELEASE SAVEPOINT {savepoint}")
            raise
        return new_attempt_id

    def submit_attempt(
        self,
        attempt_id: str,
        answers: Iterable[dict[str, Any]],
        score: float | None,
        total: int,
        duration_ms: int,
        assistance: dict[str, Any] | None = None,
        completed_at: int | None = None,
    ) -> bool:
        """Idempotently mark an attempt completed and store per-question answers."""
        completed_at = _now() if completed_at is None else completed_at
        with self.conn:
            row = self.conn.execute(
                "SELECT status FROM attempts WHERE id=?", (attempt_id,)
            ).fetchone()
            if row is None:
                raise ValueError("答题会话不存在")
            if row["status"] == "completed":
                return False
            self.conn.execute(
                """UPDATE attempts SET status='completed', score=?, total=?, completed_at=?,
                   updated_at=?, duration_ms=?, assistance_json=COALESCE(?,assistance_json)
                   WHERE id=? AND status='in_progress'""",
                (
                    None if score is None else float(score),
                    int(total),
                    completed_at,
                    completed_at,
                    int(duration_ms),
                    json.dumps(assistance, ensure_ascii=False) if assistance is not None else None,
                    attempt_id,
                ),
            )
            for answer in answers:
                self.conn.execute(
                    """INSERT INTO attempt_answers(attempt_id,question_id,ordinal,choice,correct,
                       flagged,elapsed_ms,error_cause) VALUES(?,?,?,?,?,?,?,?)
                       ON CONFLICT(attempt_id,question_id) DO UPDATE SET choice=excluded.choice,
                       correct=excluded.correct,flagged=excluded.flagged,
                       elapsed_ms=excluded.elapsed_ms,error_cause=excluded.error_cause""",
                    (
                        attempt_id,
                        answer["question_id"],
                        int(answer.get("ordinal", 0)),
                        answer.get("choice"),
                        int(answer.get("correct", 0)),
                        int(answer.get("flagged", 0)),
                        int(answer.get("elapsed_ms", 0)),
                        answer.get("error_cause", ""),
                    ),
                )
        return True

    def save_completed_rubric(
        self,
        attempt_id: str,
        rubric_scores: dict[str, int],
        score: float,
        total: int,
        material_id: str | None = None,
    ) -> None:
        """Update rubric/score fields only for a completed writing attempt."""
        if not rubric_scores or any(type(v) is not int or not 0 <= v <= 5 for v in rubric_scores.values()):
            raise ValueError("自评分数必须是 0–5 的整数")
        with self.conn:
            row = self.conn.execute(
                "SELECT id, material_id, kind, status, draft_json, assistance_json FROM attempts WHERE id=?",
                (attempt_id,),
            ).fetchone()
            if row is None:
                raise ValueError("答题会话不存在")
            if row["status"] != "completed" or row["kind"] != "writing":
                raise ValueError("只能更新已提交写作记录的自评")
            if material_id is not None and row["material_id"] != material_id:
                raise ValueError("会话与当前写作材料不匹配")
            try:
                draft = json.loads(row["draft_json"] or "{}")
                if not isinstance(draft, dict):
                    draft = {}
            except ValueError:
                draft = {}
            try:
                assistance = json.loads(row["assistance_json"] or "{}")
                if not isinstance(assistance, dict):
                    assistance = {}
            except ValueError:
                assistance = {}
            clean_rubric = {str(k): int(v) for k, v in rubric_scores.items()}
            draft["rubric"] = clean_rubric
            assistance["rubric"] = clean_rubric
            self.conn.execute(
                """UPDATE attempts SET score=?, total=?, draft_json=?, assistance_json=?, updated_at=?
                   WHERE id=? AND status='completed' AND kind='writing'""",
                (
                    float(score),
                    int(total),
                    json.dumps(draft, ensure_ascii=False),
                    json.dumps(assistance, ensure_ascii=False),
                    _now(),
                    attempt_id,
                ),
            )

    def attempt_answers(self, attempt_id: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM attempt_answers WHERE attempt_id=? ORDER BY ordinal", (attempt_id,)
        ).fetchall()

    def set_error_cause(self, attempt_id: str, question_id: str, cause: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE attempt_answers SET error_cause=? WHERE attempt_id=? AND question_id=?",
                (cause, attempt_id, question_id),
            )

    def add_event(self, attempt_id: str, kind: str, payload: dict[str, Any] | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO events(attempt_id,kind,payload_json,at) VALUES(?,?,?,?)",
                (attempt_id, kind, json.dumps(payload or {}, ensure_ascii=False), _now()),
            )

    def attempt_history(
        self, kind: str | None = None, level: str | None = None, limit: int = 50
    ) -> list[sqlite3.Row]:
        sql = "SELECT * FROM attempts WHERE status='completed'"
        clauses, values = [], []
        if kind:
            clauses.append("kind=?")
            values.append(kind)
        if level:
            clauses.append("level=?")
            values.append(level)
        if clauses:
            sql += " AND " + " AND ".join(clauses)
        sql += " ORDER BY completed_at DESC, rowid DESC LIMIT ?"
        values.append(int(limit))
        return self.conn.execute(sql, tuple(values)).fetchall()

    def wrong_answers(self, kind: str | None = None, limit: int = 60) -> list[sqlite3.Row]:
        sql = """SELECT aa.*, a.completed_at, a.mode, m.title, m.kind AS material_kind, m.level
                 FROM attempt_answers aa
                 JOIN attempts a ON a.id=aa.attempt_id
                 JOIN materials m ON m.id=a.material_id
                 WHERE aa.correct=0"""
        values: list[Any] = []
        if kind:
            sql += " AND a.kind=?"
            values.append(kind)
        sql += " ORDER BY a.completed_at DESC LIMIT ?"
        values.append(int(limit))
        return self.conn.execute(sql, tuple(values)).fetchall()

    # ----------------------------------------------------------- plans/progress
    def get_plan(self, day: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM plans WHERE day=?", (day,)).fetchone()

    def save_plan(self, day: str, items: list[dict[str, Any]]) -> None:
        with self.conn:
            self.conn.execute(
                """INSERT INTO plans(day,generated_at,items_json,completed_json)
                   VALUES(?,?,?,?)
                   ON CONFLICT(day) DO UPDATE SET generated_at=excluded.generated_at,
                   items_json=excluded.items_json""",
                (day, _now(), json.dumps(items, ensure_ascii=False), "[]"),
            )

    def set_plan_completed(self, day: str, completed: list[str]) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE plans SET completed_json=? WHERE day=?",
                (json.dumps(completed, ensure_ascii=False), day),
            )

    def reading_progress(self, material_id: str) -> dict[str, int]:
        row = self.conn.execute(
            "SELECT * FROM reading_progress WHERE material_id=?", (material_id,)
        ).fetchone()
        if not row:
            return {"last_question": 0, "splitter_pos": 550, "scroll_value": 0, "single_view": 0}
        return {key: int(row[key]) for key in ("last_question", "splitter_pos", "scroll_value", "single_view")}

    def save_reading_progress(
        self, material_id: str, last_question: int, splitter_pos: int, scroll_value: int, single_view: int
    ) -> None:
        with self.conn:
            self.conn.execute(
                """INSERT INTO reading_progress(material_id,last_question,splitter_pos,
                   scroll_value,single_view,updated_at) VALUES(?,?,?,?,?,?)
                   ON CONFLICT(material_id) DO UPDATE SET last_question=excluded.last_question,
                   splitter_pos=excluded.splitter_pos,scroll_value=excluded.scroll_value,
                   single_view=excluded.single_view,updated_at=excluded.updated_at""",
                (material_id, int(last_question), int(splitter_pos), int(scroll_value), int(single_view), _now()),
            )

    # --------------------------------------------------------------- settings
    def get_setting(self, key: str, default: str = "") -> str:
        return self.get_meta(f"setting.{key}", default)

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self._set_meta(f"setting.{key}", str(value))

    # ---------------------------------------------------------------- backup
    def backup(self, target: str | Path, include_content: bool = True) -> Path:
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp) / "study.sqlite3"
            dest = sqlite3.connect(str(snapshot))
            try:
                self.conn.backup(dest)
            finally:
                dest.close()
            manifest = {
                "app": "CET Sprint",
                "schema_version": SCHEMA_VERSION,
                "content_layout": BACKUP_CONTENT_LAYOUT,
                "created_at": _now(),
                "cards": self.conn.execute("SELECT COUNT(*) c FROM cards").fetchone()["c"],
                "attempts": self.conn.execute("SELECT COUNT(*) c FROM attempts").fetchone()["c"],
                "materials": self.conn.execute("SELECT COUNT(*) c FROM materials").fetchone()["c"],
            }
            tmp_zip: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    dir=str(target.parent),
                    prefix=f".{target.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as handle:
                    tmp_zip = Path(handle.name)
                with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.write(snapshot, "study.sqlite3")
                    zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
                    if include_content:
                        written: set[str] = set()
                        for row in self.conn.execute(
                            "SELECT id, audio_path FROM materials WHERE audio_path<>'' ORDER BY id"
                        ):
                            material_id = str(row["id"] or "").strip()
                            audio = Path(row["audio_path"])
                            if (
                                not _is_safe_material_id(material_id)
                                or not _is_safe_filename(audio.name)
                                or not audio.is_file()
                            ):
                                continue
                            arcname = f"content/{material_id}/{audio.name}"
                            if arcname not in written:
                                zf.write(audio, arcname)
                                written.add(arcname)
                os.replace(tmp_zip, target)
                tmp_zip = None
            finally:
                if tmp_zip is not None:
                    try:
                        tmp_zip.unlink(missing_ok=True)
                    except OSError:
                        pass
        return target

    @staticmethod
    def inspect_backup(path: str | Path) -> dict[str, Any]:
        path = Path(path)
        with zipfile.ZipFile(path, "r") as zf:
            names = zf.namelist()
            if "study.sqlite3" not in names or "manifest.json" not in names:
                raise ValueError("备份缺少 study.sqlite3 或 manifest.json。")
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            with tempfile.TemporaryDirectory() as tmp:
                staged_db = Path(tmp) / "study.sqlite3"
                _copy_zip_member_to_file(zf, zf.getinfo("study.sqlite3"), staged_db)
                conn = sqlite3.connect(str(staged_db))
                try:
                    conn.execute("SELECT COUNT(*) FROM cards").fetchone()
                finally:
                    conn.close()
            return manifest

    @staticmethod
    def restore_backup(
        path: str | Path,
        data_dir: str | Path,
        *,
        warnings: list[str] | None = None,
    ) -> Path:
        """Restore into ``data_dir`` and return the restored database path.

        The caller must close its current database first. Existing files are
        kept as ``*.before-restore`` before being replaced. Newly extracted
        audio files are written to a unique per-restore subtree so an error
        before or during the final database switch never overwrites audio
        referenced by the existing database.
        """
        path = Path(path)
        data_dir = Path(data_dir).expanduser().absolute()
        data_dir.mkdir(parents=True, exist_ok=True)
        content_dir = data_dir / "content"
        content_dir.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(path, "r") as zf:
            db_infos = [info for info in zf.infolist() if info.filename == "study.sqlite3" and not info.is_dir()]
            if not db_infos:
                raise ValueError("备份缺少 study.sqlite3。")
            db_info = db_infos[-1]

            isolated_entries: dict[tuple[str, str], list[zipfile.ZipInfo]] = {}
            flat_entries: dict[str, list[zipfile.ZipInfo]] = {}
            for info in zf.infolist():
                parsed = _parse_content_member(info)
                if parsed is None:
                    continue
                kind, material_id, filename = parsed
                if kind == "isolated" and material_id is not None:
                    isolated_entries.setdefault((material_id, filename), []).append(info)
                elif kind == "flat":
                    flat_entries.setdefault(filename, []).append(info)

            restore_root = content_dir / f"restored-{_now()}-{uuid.uuid4().hex[:8]}"
            with tempfile.TemporaryDirectory() as tmp:
                tmp_root = Path(tmp)
                staged_db = tmp_root / "study.sqlite3"
                _copy_zip_member_to_file(zf, db_info, staged_db)

                files_to_write: list[tuple[Path, Path]] = []
                updates: list[tuple[str, str, str]] = []
                issue_list: list[str] = []
                conn = sqlite3.connect(str(staged_db))
                conn.row_factory = sqlite3.Row
                try:
                    has_materials = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='materials'"
                    ).fetchone()
                    if has_materials is not None:
                        rows = conn.execute(
                            "SELECT id, title, audio_path, content_json FROM materials ORDER BY id"
                        ).fetchall()
                        candidates: list[dict[str, Any]] = []
                        flat_claimants: dict[str, list[dict[str, Any]]] = {}
                        for row in rows:
                            material_id = str(row["id"] or "").strip()
                            if not _is_safe_material_id(material_id):
                                continue
                            raw_json = row["content_json"] or ""
                            try:
                                content_obj = json.loads(raw_json) if raw_json else {}
                            except ValueError:
                                content_obj = {}
                            if not isinstance(content_obj, dict):
                                content_obj = {}
                            raw_audio_path = str(row["audio_path"] or "").strip() or str(
                                content_obj.get("audio_path") or ""
                            ).strip()
                            if not raw_audio_path:
                                continue
                            raw_name = str(content_obj.get("audio_name") or "").strip()
                            audio_name = raw_name if _is_safe_filename(raw_name) else _extract_basename(raw_audio_path)
                            if not _is_safe_filename(audio_name):
                                continue
                            expected_hash = str(content_obj.get("audio_hash") or "").strip().lower()
                            raw_bytes = content_obj.get("audio_bytes")
                            expected_bytes = raw_bytes if type(raw_bytes) is int and raw_bytes > 0 else None
                            item = {
                                "id": material_id,
                                "title": str(row["title"] or "").strip() or material_id,
                                "audio_name": audio_name,
                                "content_obj": content_obj,
                                "expected_hash": expected_hash,
                                "expected_bytes": expected_bytes,
                            }
                            candidates.append(item)
                            if (material_id, audio_name) not in isolated_entries:
                                flat_claimants.setdefault(audio_name, []).append(item)

                        stage_idx = 0
                        for item in candidates:
                            material_id = item["id"]
                            title = item["title"]
                            audio_name = item["audio_name"]
                            iso_list = isolated_entries.get((material_id, audio_name), [])
                            chosen_info: zipfile.ZipInfo | None = None
                            reason = ""
                            if len(iso_list) == 1:
                                chosen_info = iso_list[0]
                            elif len(iso_list) > 1:
                                reason = "备份中存在重复的隔离音频条目"
                            else:
                                flat_list = flat_entries.get(audio_name, [])
                                claimants = flat_claimants.get(audio_name, [])
                                if len(flat_list) == 0:
                                    reason = "备份中缺失音频文件"
                                elif len(flat_list) > 1:
                                    reason = "旧版平铺备份中存在重复同名音频条目"
                                elif len(claimants) > 1:
                                    reason = "旧版平铺备份存在同名音频歧义"
                                else:
                                    chosen_info = flat_list[0]

                            if chosen_info is not None:
                                stage_idx += 1
                                staged_audio = tmp_root / f"audio_{stage_idx}"
                                actual_bytes, actual_sha = _copy_zip_member_to_file(zf, chosen_info, staged_audio)
                                if item["expected_hash"] and actual_sha != item["expected_hash"]:
                                    reason = "音频哈希与记录不一致"
                                    chosen_info = None
                                elif item["expected_bytes"] is not None and actual_bytes != item["expected_bytes"]:
                                    reason = "音频大小与记录不一致"
                                    chosen_info = None

                            if chosen_info is None:
                                issue_list.append(f"{title}（{audio_name}）：{reason}")
                                content_obj = dict(item["content_obj"])
                                content_obj["audio_path"] = ""
                                content_obj.setdefault("audio_name", audio_name)
                                updates.append(
                                    (
                                        "",
                                        json.dumps(content_obj, ensure_ascii=False),
                                        material_id,
                                    )
                                )
                                continue

                            canonical_target = content_dir / material_id / audio_name
                            if (
                                canonical_target.is_file()
                                and not canonical_target.is_symlink()
                                and _sha256_file(canonical_target) == actual_sha
                            ):
                                target_audio = canonical_target
                            else:
                                target_audio = restore_root / material_id / audio_name
                                if not target_audio.resolve().is_relative_to(content_dir.resolve()):
                                    issue_list.append(f"{title}（{audio_name}）：目标路径校验失败")
                                    content_obj = dict(item["content_obj"])
                                    content_obj["audio_path"] = ""
                                    content_obj.setdefault("audio_name", audio_name)
                                    updates.append(
                                        (
                                            "",
                                            json.dumps(content_obj, ensure_ascii=False),
                                            material_id,
                                        )
                                    )
                                    continue
                                files_to_write.append((staged_audio, target_audio))

                            content_obj = dict(item["content_obj"])
                            content_obj["audio_path"] = str(target_audio)
                            content_obj.setdefault("audio_name", audio_name)
                            updates.append(
                                (
                                    str(target_audio),
                                    json.dumps(content_obj, ensure_ascii=False),
                                    material_id,
                                )
                            )

                        if updates:
                            with conn:
                                conn.executemany(
                                    "UPDATE materials SET audio_path=?, content_json=? WHERE id=?",
                                    updates,
                                )
                finally:
                    conn.close()

                created_restore_root = False
                try:
                    for staged_audio, target_audio in files_to_write:
                        target_audio.parent.mkdir(parents=True, exist_ok=True)
                        created_restore_root = True
                        _atomic_copy_file(staged_audio, target_audio)

                    db_target = data_dir / "study.sqlite3"
                    if db_target.exists():
                        _backup_existing_db(db_target, _before_restore_path(db_target))
                    _atomic_copy_file(staged_db, db_target)
                except BaseException:
                    if created_restore_root:
                        shutil.rmtree(restore_root, ignore_errors=True)
                    raise

                for sidecar in (
                    data_dir / "study.sqlite3-wal",
                    data_dir / "study.sqlite3-shm",
                ):
                    try:
                        sidecar.unlink(missing_ok=True)
                    except OSError:
                        pass

                if warnings is not None:
                    warnings.extend(issue_list)
        return db_path_if_exists(data_dir)


BACKUP_CONTENT_LAYOUT = "by_material_id"
_SAFE_FILENAME_RE = re.compile(r"[^/\\:\x00]+\Z")
_SAFE_MATERIAL_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,120}\Z")


def _is_safe_filename(name: str) -> bool:
    return bool(name) and name not in {".", ".."} and bool(_SAFE_FILENAME_RE.fullmatch(name))


def _is_safe_material_id(material_id: str) -> bool:
    return bool(material_id) and material_id not in {".", ".."} and bool(_SAFE_MATERIAL_ID_RE.fullmatch(material_id))


def _extract_basename(raw_path: str) -> str:
    text = str(raw_path or "").strip()
    if not text:
        return ""
    if "\\" in text or PureWindowsPath(text).drive:
        name = PureWindowsPath(text).name
    else:
        name = PurePosixPath(text).name
    return name if _is_safe_filename(name) else ""


def _parse_content_member(info: zipfile.ZipInfo) -> tuple[str, str | None, str] | None:
    if info.is_dir():
        return None
    if stat.S_ISLNK(info.external_attr >> 16):
        return None
    raw = info.filename
    if not raw or "\\" in raw or "\x00" in raw or raw.startswith("/"):
        return None
    parts = raw.split("/")
    if parts[0] != "content" or any(part in {"", ".", ".."} for part in parts):
        return None
    if len(parts) == 3 and _is_safe_material_id(parts[1]) and _is_safe_filename(parts[2]):
        return ("isolated", parts[1], parts[2])
    if len(parts) == 2 and _is_safe_filename(parts[1]):
        return ("flat", None, parts[1])
    return None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(256 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_zip_member_to_file(zf: zipfile.ZipFile, info: zipfile.ZipInfo, dest: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    total = 0
    with zf.open(info, "r") as src, dest.open("wb") as out:
        for chunk in iter(lambda: src.read(256 * 1024), b""):
            out.write(chunk)
            digest.update(chunk)
            total += len(chunk)
    return total, digest.hexdigest()


def _atomic_copy_file(src: Path, dest: Path) -> None:
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=str(dest.parent),
            prefix=f".{dest.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
        shutil.copy2(src, tmp_path)
        os.replace(tmp_path, dest)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _before_restore_path(db_target: Path) -> Path:
    stamp = _now()
    candidate = db_target.with_suffix(f".before-restore-{stamp}.sqlite3")
    counter = 1
    while candidate.exists():
        candidate = db_target.with_suffix(f".before-restore-{stamp}-{counter}.sqlite3")
        counter += 1
    return candidate


def _backup_existing_db(db_target: Path, backup_name: Path) -> None:
    try:
        src = sqlite3.connect(str(db_target))
        try:
            dst = sqlite3.connect(str(backup_name))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
    except sqlite3.Error:
        shutil.copy2(db_target, backup_name)


def db_path_if_exists(data_dir: Path) -> Path:
    return Path(data_dir) / "study.sqlite3"


@contextmanager
def open_database(path: str | Path):
    db = Database(path)
    try:
        yield db
    finally:
        db.close()
