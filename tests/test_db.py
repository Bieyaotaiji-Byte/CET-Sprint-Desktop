"""Database migration, scheduling state and backup tests."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from cet_sprint.db import Database


HEADER = "level\tword\tipa\tgloss_line\tsource\n"


def test_ingest_and_rate_cards(db):
    added, updated, duplicate, bad = db.ingest_cards(
        HEADER + "CET6\tmeticulous\t/mə'tɪkjələs/\t细致的\t自编\n"
        "CET6\tmeticulous\t/mə'tɪkjələs/\t细致的\t自编\n"
        "CET5\twrong\t\t错误级别\t自编\n"
    )
    assert (added, updated, duplicate, bad) == (1, 0, 1, 1)
    card = db.cards("CET6", now=0)[0]
    due = db.rate_card(card["id"], "good", now=1000)
    assert due == 1000 + 86400 * 3
    assert db.vocabulary_stats("CET6")["reviews"] == 1
    miss_due = db.rate_card(card["id"], "again", now=2000)
    assert miss_due == 2600
    assert db.cards("CET6", now=2001, mistakes=True)[0]["id"] == card["id"]


def test_legacy_cards_table_is_migrated_additively(tmp_path):
    path = tmp_path / "study.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE cards(id INTEGER PRIMARY KEY, level TEXT NOT NULL, word TEXT NOT NULL,
        norm TEXT NOT NULL, ipa TEXT NOT NULL DEFAULT '', gloss TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '', page INTEGER, due INTEGER NOT NULL DEFAULT 0,
        lapses INTEGER NOT NULL DEFAULT 0, active_miss INTEGER NOT NULL DEFAULT 0,
        UNIQUE(level,norm))"""
    )
    conn.execute("INSERT INTO cards(level,word,norm,gloss,due) VALUES('CET6','legacy','legacy','旧词',0)")
    conn.commit()
    conn.close()
    database = Database(path)
    try:
        row = database.cards("CET6", now=0)[0]
        assert row["word"] == "legacy"
        assert row["created_at"] == 0
        assert database.get_meta("schema_version") == "2"
    finally:
        database.close()


def test_legacy_listening_is_imported_and_renamed(tmp_path):
    legacy = tmp_path / "listening.sqlite3"
    conn = sqlite3.connect(legacy)
    conn.execute(
        """CREATE TABLE listening_attempts(id INTEGER PRIMARY KEY, deck TEXT, completed INTEGER,
        correct INTEGER, total INTEGER, wrong TEXT)"""
    )
    conn.execute(
        "INSERT INTO listening_attempts(deck,completed,correct,total,wrong) VALUES('deck-a',1700000000,3,5,'[1,4]')"
    )
    conn.commit()
    conn.close()

    database = Database(tmp_path / "study.sqlite3")
    try:
        row = database.conn.execute("SELECT * FROM attempts WHERE legacy=1").fetchone()
        assert row is not None
        assert row["score"] == 3
        assert row["total"] == 5
        assert json.loads(row["draft_json"])["wrong_questions"] == [1, 4]
        assert Path(tmp_path / "listening.sqlite3.legacy").is_file()
        assert not legacy.exists()
        assert database.get_meta("legacy_listening_migrated") == "1"
    finally:
        database.close()


def test_backup_inspect_and_restore_roundtrip(db, tmp_path):
    db.ingest_cards(HEADER + "CET6\tbackup\t\t备份词\t自编\n")
    db.set_setting("level", "CET4")
    target = tmp_path / "backup.zip"
    db.backup(target)
    manifest = db.inspect_backup(target)
    assert manifest["schema_version"] == 2
    assert manifest["cards"] == 1

    restored_path = Database.restore_backup(target, tmp_path / "restored")
    restored = Database(restored_path)
    try:
        assert restored.get_setting("level") == "CET4"
        assert restored.cards("CET6", now=int(time.time()))[0]["word"] == "backup"
    finally:
        restored.close()


def test_attempt_submission_is_idempotent(db):
    db.upsert_material(
        {
            "id": "m1",
            "kind": "reading",
            "level": "CET6",
            "title": "Test",
            "questions": [{"id": "q1", "ordinal": 0, "prompt": "p", "choices": ["a", "b"], "correct": 1}],
        }
    )
    attempt = db.create_attempt("m1", "reading", "strict", "CET6", 1)
    first = db.submit_attempt(
        attempt,
        [{"question_id": "q1", "ordinal": 0, "choice": 1, "correct": 1}],
        score=1,
        total=1,
        duration_ms=1000,
    )
    second = db.submit_attempt(
        attempt,
        [{"question_id": "q1", "ordinal": 0, "choice": 0, "correct": 0}],
        score=0,
        total=1,
        duration_ms=1000,
    )
    assert first is True
    assert second is False
    row = db.get_attempt(attempt)
    assert row["status"] == "completed"
    assert row["score"] == 1


def test_reading_progress_roundtrip(db):
    assert db.reading_progress("m1")["last_question"] == 0
    db.save_reading_progress("m1", 2, 600, 120, 1)
    saved = db.reading_progress("m1")
    assert saved == {"last_question": 2, "splitter_pos": 600, "scroll_value": 120, "single_view": 1}
