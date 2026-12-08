"""Database migration, scheduling state and backup tests."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from cet_sprint.db import Database


HEADER = "level\tword\tipa\tgloss_line\tsource\n"


def test_ingest_and_rate_cards(db):
    from datetime import datetime, timezone
    import fsrs

    added, updated, duplicate, bad = db.ingest_cards(
        HEADER + "CET6\tmeticulous\t/mə'tɪkjələs/\t细致的\t自编\n"
        "CET6\tmeticulous\t/mə'tɪkjələs/\t细致的\t自编\n"
        "CET5\twrong\t\t错误级别\t自编\n"
    )
    assert (added, updated, duplicate, bad) == (1, 0, 1, 1)
    card = db.cards("CET6", now=0)[0]
    sched = fsrs.Scheduler(enable_fuzzing=False)
    ref_card, _ = sched.review_card(fsrs.Card(card_id=card["id"]), fsrs.Rating.Good, datetime.fromtimestamp(1000, tz=timezone.utc))
    due = db.rate_card(card["id"], "good", now=1000, enable_fuzzing=False)
    assert due == int(ref_card.due.timestamp())
    assert db.vocabulary_stats("CET6")["reviews"] == 1
    ref_miss, _ = sched.review_card(ref_card, fsrs.Rating.Again, datetime.fromtimestamp(2000, tz=timezone.utc))
    miss_due = db.rate_card(card["id"], "again", now=2000, enable_fuzzing=False)
    assert miss_due == int(ref_miss.due.timestamp())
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
        assert legacy.is_file()
        assert not Path(tmp_path / "listening.sqlite3.legacy").exists()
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


def test_default_data_dir_single_layer_env_override_and_dual_root_protection(tmp_path, monkeypatch):
    import hashlib
    from PySide6.QtCore import QStandardPaths
    from cet_sprint.paths import default_data_dir, dual_data_roots, save_active_data_root

    app_root = tmp_path / "app_root"
    canonical = app_root / "CET Sprint"
    nested = canonical / "CET Sprint"
    monkeypatch.delenv("CET_SPRINT_DATA_DIR", raising=False)

    # Qt returning single-layer AppDataLocation resolves to canonical.
    monkeypatch.setattr(QStandardPaths, "writableLocation", lambda _loc: str(canonical))
    assert default_data_dir() == canonical
    assert dual_data_roots() is None

    # Qt returning double-layer AppDataLocation collapses to single-layer canonical.
    monkeypatch.setattr(QStandardPaths, "writableLocation", lambda _loc: str(nested))
    assert default_data_dir() == canonical
    assert dual_data_roots() is None

    # Explicit CET_SPRINT_DATA_DIR override is strictly respected.
    custom = tmp_path / "custom-data"
    monkeypatch.setenv("CET_SPRINT_DATA_DIR", str(custom))
    assert default_data_dir() == custom.resolve()
    assert dual_data_roots() is None
    monkeypatch.delenv("CET_SPRINT_DATA_DIR", raising=False)

    # Data written only in 0.2.0 double-nested layout is not silently hidden.
    nested.mkdir(parents=True)
    nested_db = Database(nested / "study.sqlite3")
    nested_db.ingest_cards(HEADER + "CET6\tnestedword\t\t双层已有词\t自编\n")
    nested_db.conn.execute(
        "UPDATE cards SET sentence=?, material_id=? WHERE word='nestedword'",
        ("Nested sentence context.", "reading-quiet-boredom"),
    )
    nested_db.conn.commit()
    nested_db.save_reading_progress("reading-quiet-boredom", 3, 610, 240, 1)
    nested_db.save_plan("2026-12-05", [{"kind": "reading", "id": "reading-quiet-boredom"}])
    nested_db.record_exposure("reading-quiet-boredom", kind="seen")
    nested_db.close()
    assert default_data_dir() == nested
    assert dual_data_roots() is None

    # When both single-layer legacy DB and nested DB exist, neither is auto-merged or overwritten.
    legacy_conn = sqlite3.connect(canonical / "study.sqlite3")
    legacy_conn.executescript(
        """CREATE TABLE cards(id INTEGER PRIMARY KEY, level TEXT NOT NULL, word TEXT NOT NULL,
        norm TEXT NOT NULL, ipa TEXT NOT NULL DEFAULT '', gloss TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '', page INTEGER, due INTEGER NOT NULL DEFAULT 0,
        lapses INTEGER NOT NULL DEFAULT 0, active_miss INTEGER NOT NULL DEFAULT 0,
        UNIQUE(level,norm));
        CREATE TABLE reviews(id INTEGER PRIMARY KEY, card_id INTEGER NOT NULL REFERENCES cards(id),
        reviewed INTEGER NOT NULL, rating TEXT NOT NULL, due INTEGER NOT NULL);"""
    )
    legacy_conn.execute("INSERT INTO cards(level,word,norm,gloss,due) VALUES('CET6','oldword','oldword','旧词',0)")
    legacy_conn.execute("INSERT INTO reviews(card_id,reviewed,rating,due) VALUES(1,1700000000,'good',1700259200)")
    legacy_conn.commit()
    legacy_conn.close()

    nested_sha_before = hashlib.sha256((nested / "study.sqlite3").read_bytes()).hexdigest()
    assert dual_data_roots() == (canonical, nested)
    assert default_data_dir() == canonical

    # Opening canonical repeatedly must leave nested bytes untouched and never silently merge/drop fields.
    for _ in range(2):
        db_can = Database(canonical / "study.sqlite3")
        try:
            words = {row["word"] for row in db_can.cards("CET6", now=int(time.time()))}
            assert words == {"oldword"}
            assert db_can.vocabulary_stats("CET6")["reviews"] == 1
        finally:
            db_can.close()
    assert hashlib.sha256((nested / "study.sqlite3").read_bytes()).hexdigest() == nested_sha_before

    # Explicitly selecting nested persists across repeated startups and keeps sentence/material_id/reading_progress/plans/exposures intact.
    canonical_sha_before = hashlib.sha256((canonical / "study.sqlite3").read_bytes()).hexdigest()
    assert save_active_data_root(canonical, "nested") == nested
    assert default_data_dir() == nested
    for _ in range(2):
        db_nes = Database(nested / "study.sqlite3")
        try:
            card = [r for r in db_nes.cards("CET6", now=int(time.time())) if r["word"] == "nestedword"][0]
            assert card["sentence"] == "Nested sentence context."
            assert card["material_id"] == "reading-quiet-boredom"
            assert db_nes.reading_progress("reading-quiet-boredom") == {
                "last_question": 3,
                "splitter_pos": 610,
                "scroll_value": 240,
                "single_view": 1,
            }
            assert db_nes.get_plan("2026-12-05") is not None
            assert db_nes.exposure_count("reading-quiet-boredom") == 1
        finally:
            db_nes.close()
    assert hashlib.sha256((canonical / "study.sqlite3").read_bytes()).hexdigest() == canonical_sha_before


def test_legacy_listening_drafts_migration_idempotent_and_conflict_safe(tmp_path):
    legacy_lis = tmp_path / "listening.sqlite3"
    conn = sqlite3.connect(legacy_lis)
    conn.executescript(
        """CREATE TABLE listening_attempts (
            id TEXT PRIMARY KEY, deck TEXT NOT NULL, completed INTEGER NOT NULL,
            correct INTEGER NOT NULL, total INTEGER NOT NULL, wrong TEXT NOT NULL);
        CREATE TABLE listening_drafts (
            deck TEXT PRIMARY KEY, choices TEXT NOT NULL, position INTEGER NOT NULL, updated INTEGER NOT NULL);"""
    )
    conn.execute(
        "INSERT INTO listening_attempts VALUES('att-1','deckhash11111111',1700000000,2,3,'[1]')"
    )
    conn.execute(
        "INSERT INTO listening_drafts VALUES(?,?,?,?)",
        ("deckhash11111111", '{"0":1}', 52000, 1700000200),
    )
    conn.execute(
        "INSERT INTO listening_drafts VALUES(?,?,?,?)",
        ("deckhash22222222", '{"0":0}', 18000, 1700000050),
    )
    conn.commit()
    conn.close()

    # Pre-seed a newer native in-progress draft for deckhash22222222 to test conflict preservation.
    study = tmp_path / "study.sqlite3"
    pre = Database(study)
    pre.conn.execute(
        """INSERT INTO materials(id,kind,level,title,source,license,revision,content_hash,content_json,created_at,updated_at)
           VALUES('native-mat-2','listening','CET6','Native','src','lic','1','deckhash22222222','{}',1700000000,1700000000)"""
    )
    native_aid = pre.create_attempt("native-mat-2", "listening", "assisted", "CET6", 2)
    pre.save_draft(native_aid, {"answers": {"0": 1}, "position_ms": 40000, "text": "", "current_index": 0})
    pre.conn.execute("UPDATE attempts SET updated_at=1700000900 WHERE id=?", (native_aid,))
    pre.conn.execute("DELETE FROM meta WHERE key IN ('legacy_listening_migrated','legacy_listening_drafts_migrated')")
    pre.conn.commit()
    pre.close()

    # Repeated startups must migrate attempts + non-conflicting drafts idempotently without removing listening.sqlite3.
    for _ in range(2):
        db = Database(study)
        try:
            assert legacy_lis.is_file()
            completed = db.conn.execute("SELECT * FROM attempts WHERE id='legacy:att-1'").fetchall()
            assert len(completed) == 1
            migrated_draft = db.conn.execute(
                "SELECT * FROM attempts WHERE id='legacy-draft:deckhash11111111'"
            ).fetchall()
            assert len(migrated_draft) == 1
            assert migrated_draft[0]["status"] == "in_progress"
            payload = json.loads(migrated_draft[0]["draft_json"])
            assert payload["answers"] == {"0": 1}
            assert payload["position_ms"] == 52000
            # Newer native draft on deckhash22222222 must not be overwritten by older legacy draft.
            conflict_rows = db.conn.execute(
                "SELECT * FROM attempts WHERE material_id='native-mat-2' AND status='in_progress'"
            ).fetchall()
            assert len(conflict_rows) == 1
            assert conflict_rows[0]["id"] == native_aid
            assert json.loads(conflict_rows[0]["draft_json"])["position_ms"] == 40000
        finally:
            db.close()


def test_save_active_data_root_atomic_preserves_old_marker_on_failure(tmp_path, monkeypatch):
    import os
    from cet_sprint.paths import ACTIVE_ROOT_FILE, read_active_data_root, save_active_data_root

    canonical = tmp_path / "CET Sprint"
    save_active_data_root(canonical, "canonical")
    assert read_active_data_root(canonical) == "canonical"

    monkeypatch.setattr(os, "replace", lambda _s, _d: (_ for _ in ()).throw(PermissionError("replace failed")))
    try:
        save_active_data_root(canonical, "nested")
        assert False, "Expected PermissionError"
    except PermissionError:
        pass
    assert read_active_data_root(canonical) == "canonical"
    assert [p.name for p in canonical.iterdir()] == [ACTIVE_ROOT_FILE]


def test_fsrs_four_ratings_match_official_scheduler_and_histories_diverge(db):
    from datetime import datetime, timezone
    import fsrs

    db.ingest_cards(
        HEADER
        + "CET6\talpha\t\t释义A\t自编\n"
        + "CET6\tbeta\t\t释义B\t自编\n"
        + "CET6\tgamma\t\t释义C\t自编\n"
        + "CET6\tdelta\t\t释义D\t自编\n"
        + "CET4\tepsilon\t\t四级词\t自编\n"
    )
    cet6_cards = db.cards("CET6", now=0)
    cet4_cards = db.cards("CET4", now=0)
    assert len(cet6_cards) == 4 and len(cet4_cards) == 1

    sched = fsrs.Scheduler(enable_fuzzing=False)
    t0 = 1_700_000_000
    rating_pairs = [
        ("again", fsrs.Rating.Again),
        ("hard", fsrs.Rating.Hard),
        ("good", fsrs.Rating.Good),
        ("easy", fsrs.Rating.Easy),
    ]
    for row, (name, enum_val) in zip(cet6_cards, rating_pairs):
        due = db.rate_card(row["id"], name, now=t0, enable_fuzzing=False)
        expected_card, _ = sched.review_card(
            fsrs.Card(card_id=row["id"]), enum_val, datetime.fromtimestamp(t0, tz=timezone.utc)
        )
        assert due == int(expected_card.due.timestamp())
        saved = db.card(row["id"])
        assert json.loads(saved["fsrs_state_json"]) == expected_card.to_dict()
        assert saved["fsrs_replay_status"] == "fresh"

    # Due boundary equality: due == now IS due, due > now is NOT due.
    easy_row = db.card(cet6_cards[3]["id"])
    easy_due = easy_row["due"]
    assert all(r["id"] != easy_row["id"] for r in db.cards("CET6", now=easy_due - 1))
    assert any(r["id"] == easy_row["id"] for r in db.cards("CET6", now=easy_due))

    # Two cards with different histories must produce distinct schedules.
    t1 = t0 + 86400
    t2 = t1 + 86400
    good_due = db.rate_card(cet6_cards[2]["id"], "good", now=t1, enable_fuzzing=False)
    good_due_2 = db.rate_card(cet6_cards[2]["id"], "good", now=t2, enable_fuzzing=False)
    again_due = db.rate_card(cet6_cards[0]["id"], "hard", now=t1, enable_fuzzing=False)
    again_due_2 = db.rate_card(cet6_cards[0]["id"], "good", now=t2, enable_fuzzing=False)
    assert good_due_2 != again_due_2
    assert good_due_2 > again_due_2
    # CET4 card remained completely isolated and untouched.
    assert db.card(cet4_cards[0]["id"])["due"] == 0
    assert db.card(cet4_cards[0]["id"])["fsrs_state_json"] == ""


def test_fsrs_legacy_upgrade_lazy_replay_invalid_fallback_rollback_and_backup(tmp_path):
    from datetime import datetime, timezone
    import fsrs
    import pytest

    path = tmp_path / "study.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE cards(id INTEGER PRIMARY KEY, level TEXT NOT NULL, word TEXT NOT NULL,
        norm TEXT NOT NULL, ipa TEXT NOT NULL DEFAULT '', gloss TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '', page INTEGER, due INTEGER NOT NULL DEFAULT 0,
        lapses INTEGER NOT NULL DEFAULT 0, active_miss INTEGER NOT NULL DEFAULT 0,
        UNIQUE(level,norm))"""
    )
    conn.execute(
        """CREATE TABLE reviews(id INTEGER PRIMARY KEY, card_id INTEGER NOT NULL REFERENCES cards(id),
        reviewed INTEGER NOT NULL, rating TEXT NOT NULL, due INTEGER NOT NULL)"""
    )
    conn.execute("INSERT INTO cards(id,level,word,norm,gloss,due) VALUES(1,'CET6','replayed','replayed','可回放',1700050000)")
    conn.execute("INSERT INTO cards(id,level,word,norm,gloss,due) VALUES(2,'CET6','corrupt','corrupt','无效历史',1700060000)")
    conn.execute("INSERT INTO cards(id,level,word,norm,gloss,due) VALUES(3,'CET6','untouched','untouched','未评分',1700070000)")
    # Insert out-of-id-order timestamps for card 1 to verify (reviewed, id) UTC replay order.
    conn.execute("INSERT INTO reviews(id,card_id,reviewed,rating,due) VALUES(10,1,1700010000,'good',1700269200)")
    conn.execute("INSERT INTO reviews(id,card_id,reviewed,rating,due) VALUES(11,1,1700000000,'hard',1700086400)")
    # Insert invalid historical rating for card 2.
    conn.execute("INSERT INTO reviews(id,card_id,reviewed,rating,due) VALUES(20,2,1700005000,'legacy_bad',1700090000)")
    conn.commit()
    conn.close()

    # 1) Opening upgraded DB must NOT alter any old due or reviews.
    db = Database(path)
    assert db.card(1)["due"] == 1700050000
    assert db.card(2)["due"] == 1700060000
    assert db.card(3)["due"] == 1700070000
    assert db.card(1)["fsrs_state_json"] == ""

    # 2) First new rating on card 1 replays (1700000000,'hard') then (1700010000,'good') in UTC order.
    t_now = 1700200000
    sched = fsrs.Scheduler(enable_fuzzing=False)
    ref = fsrs.Card(card_id=1)
    ref, _ = sched.review_card(ref, fsrs.Rating.Hard, datetime.fromtimestamp(1700000000, tz=timezone.utc))
    ref, _ = sched.review_card(ref, fsrs.Rating.Good, datetime.fromtimestamp(1700010000, tz=timezone.utc))
    ref, _ = sched.review_card(ref, fsrs.Rating.Good, datetime.fromtimestamp(t_now, tz=timezone.utc))

    due1 = db.rate_card(1, "good", now=t_now, enable_fuzzing=False)
    assert due1 == int(ref.due.timestamp())
    assert db.last_fsrs_replay_status == "replayed"
    assert db.card(1)["fsrs_replay_status"] == "replayed"
    assert json.loads(db.card(1)["fsrs_state_json"]) == ref.to_dict()
    # Cards 2 & 3 still untouched.
    assert db.card(2)["due"] == 1700060000
    assert db.card(3)["due"] == 1700070000

    # 3) Card 2 with invalid old rating falls back transparently, preserves old reviews untouched, does not fabricate ratings.
    ref_fresh, _ = sched.review_card(fsrs.Card(card_id=2), fsrs.Rating.Good, datetime.fromtimestamp(t_now, tz=timezone.utc))
    due2 = db.rate_card(2, "good", now=t_now, enable_fuzzing=False)
    assert due2 == int(ref_fresh.due.timestamp())
    assert db.last_fsrs_replay_status == "fallback_invalid_history"
    assert db.card(2)["fsrs_replay_status"] == "fallback_invalid_history"
    c2_reviews = db.conn.execute("SELECT id, rating FROM reviews WHERE card_id=2 ORDER BY id").fetchall()
    assert c2_reviews[0]["id"] == 20 and [r["rating"] for r in c2_reviews] == ["legacy_bad", "good"]

    # 4) Early free practice with preserve_future_due=True preserves existing long-term due & FSRS state.
    long_due = db.card(1)["due"]
    long_state = db.card(1)["fsrs_state_json"]
    assert long_due > t_now + 10
    kept_due = db.rate_card(1, "again", now=t_now + 10, preserve_future_due=True)
    assert kept_due == long_due
    assert db.last_rate_preserved_due is True
    assert db.card(1)["due"] == long_due
    assert db.card(1)["fsrs_state_json"] == long_state
    assert db.card(1)["active_miss"] == 1

    # 5) Atomic rollback on SQLite error leaves card 3 and reviews completely unchanged.
    db.conn.execute(
        """CREATE TEMP TRIGGER fail_review_insert
           BEFORE INSERT ON reviews
           BEGIN
               SELECT RAISE(ABORT, 'disk full');
           END"""
    )
    with pytest.raises(sqlite3.IntegrityError, match="disk full"):
        db.rate_card(3, "good", now=t_now)
    db.conn.execute("DROP TRIGGER temp.fail_review_insert")
    assert db.card(3)["due"] == 1700070000
    assert db.card(3)["fsrs_state_json"] == ""
    assert db.conn.execute("SELECT COUNT(*) FROM reviews WHERE card_id=3").fetchone()[0] == 0

    # 6) Reopen + backup/restore roundtrip preserves exact FSRS state and replay status.
    backup_zip = tmp_path / "fsrs_backup.zip"
    db.backup(backup_zip)
    db.close()

    with Database(path) as reopened:
        assert reopened.card(1)["fsrs_state_json"] == long_state
        assert reopened.card(2)["fsrs_replay_status"] == "fallback_invalid_history"

    restored_path = Database.restore_backup(backup_zip, tmp_path / "restored")
    with Database(restored_path) as restored:
        assert restored.card(1)["fsrs_state_json"] == long_state
        assert restored.card(1)["due"] == long_due
        assert restored.card(2)["fsrs_replay_status"] == "fallback_invalid_history"
        assert restored.card(3)["due"] == 1700070000


def test_fsrs_early_practice_marker_paired_replay_states_reopen_and_rollback(tmp_path):
    from datetime import datetime, timezone
    import fsrs
    import pytest
    from cet_sprint.db import EARLY_PRACTICE_MODE

    path = tmp_path / "paired_legacy.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE cards(id INTEGER PRIMARY KEY, level TEXT NOT NULL, word TEXT NOT NULL,
        norm TEXT NOT NULL, ipa TEXT NOT NULL DEFAULT '', gloss TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '', page INTEGER, due INTEGER NOT NULL DEFAULT 0,
        lapses INTEGER NOT NULL DEFAULT 0, active_miss INTEGER NOT NULL DEFAULT 0,
        UNIQUE(level,norm))"""
    )
    conn.execute(
        """CREATE TABLE reviews(id INTEGER PRIMARY KEY, card_id INTEGER NOT NULL REFERENCES cards(id),
        reviewed INTEGER NOT NULL, rating TEXT NOT NULL, due INTEGER NOT NULL,
        mode TEXT NOT NULL DEFAULT 'vocab', elapsed_ms INTEGER NOT NULL DEFAULT 0)"""
    )
    # Two identical synthetic legacy cards (empty fsrs_state_json):
    # 101 = control, 102 = experimental (early mistake review before first formal rating).
    conn.execute(
        "INSERT INTO cards(id,level,word,norm,gloss,due,active_miss) VALUES(101,'CET6','ctrl','ctrl','控制组',1700100000,1)"
    )
    conn.execute(
        "INSERT INTO cards(id,level,word,norm,gloss,due,active_miss) VALUES(102,'CET6','exp','exp','实验组',1700100000,1)"
    )
    conn.execute(
        "INSERT INTO reviews(id,card_id,reviewed,rating,due,mode,elapsed_ms) VALUES(1,101,1700000000,'easy',1700100000,'vocab',0)"
    )
    conn.execute(
        "INSERT INTO reviews(id,card_id,reviewed,rating,due,mode,elapsed_ms) VALUES(2,102,1700000000,'easy',1700100000,'vocab',0)"
    )
    conn.commit()
    conn.close()

    db = Database(path)
    assert db.card(101)["fsrs_state_json"] == ""
    assert db.card(102)["fsrs_state_json"] == ""
    assert db.log_count() == 2

    # Experimental card does early mistake-review 'again' at 1700080000 while due=1700100000.
    kept_due = db.rate_card(102, "again", now=1700080000, preserve_future_due=True)
    assert kept_due == 1700100000
    assert db.last_rate_preserved_due is True
    assert db.card(102)["due"] == 1700100000
    assert db.card(102)["fsrs_state_json"] == ""
    assert db.card(102)["active_miss"] == 1
    assert db.card(102)["lapses"] == 1

    # Early practice is tagged independently, old row mode is untouched, and practice/mistakes/log still show it.
    exp_rows = db.conn.execute(
        "SELECT id, reviewed, rating, mode FROM reviews WHERE card_id=102 ORDER BY id"
    ).fetchall()
    assert [(r["id"], r["reviewed"], r["rating"], r["mode"]) for r in exp_rows] == [
        (2, 1700000000, "easy", "vocab"),
        (3, 1700080000, "again", EARLY_PRACTICE_MODE),
    ]
    assert db.log_count() == 3
    assert db.vocabulary_stats("CET6")["reviews"] == 3
    assert any(r["id"] == 102 for r in db.cards("CET6", mistakes=True))

    # Reopen DB to ensure persistence across restart before formal due rating.
    db.close()
    db = Database(path)

    # Both control and experimental receive formal 'good' at due=1700100000 -> identical due and FSRS state.
    ctrl_due = db.rate_card(101, "good", now=1700100000, enable_fuzzing=False)
    exp_due = db.rate_card(102, "good", now=1700100000, enable_fuzzing=False)
    assert ctrl_due == 1701223200
    assert exp_due == ctrl_due
    ctrl_state = json.loads(db.card(101)["fsrs_state_json"])
    exp_state = json.loads(db.card(102)["fsrs_state_json"])
    ctrl_state.pop("card_id")
    exp_state.pop("card_id")
    assert exp_state == ctrl_state
    assert db.card(101)["fsrs_replay_status"] == "replayed"
    assert db.card(102)["fsrs_replay_status"] == "replayed"
    # Historical mode untouched; early row preserved; formal row logged as 'vocab'.
    exp_modes = [
        r["mode"]
        for r in db.conn.execute("SELECT mode FROM reviews WHERE card_id=102 ORDER BY id").fetchall()
    ]
    assert exp_modes == ["vocab", EARLY_PRACTICE_MODE, "vocab"]

    # Existing Learning / Review / Relearning cards must not regress after early practice.
    db.ingest_cards(
        "level,word,gloss\n"
        "CET6,statelearnctrl,L控制\n"
        "CET6,statelearnexp,L实验\n"
        "CET6,staterevctrl,R控制\n"
        "CET6,staterevexp,R实验\n"
        "CET6,staterelearnctrl,RL控制\n"
        "CET6,staterelearnexp,RL实验\n"
    )
    by_word = {r["word"]: r["id"] for r in db.cards("CET6", now=10**12)}
    t0 = 1700500000
    # Learning (again -> State.Learning)
    l_due = db.rate_card(by_word["statelearnctrl"], "again", now=t0, enable_fuzzing=False)
    assert db.rate_card(by_word["statelearnexp"], "again", now=t0, enable_fuzzing=False) == l_due
    assert fsrs.Card.from_dict(json.loads(db.card(by_word["statelearnexp"])["fsrs_state_json"])).state == fsrs.State.Learning
    # Review (easy -> State.Review)
    r_due = db.rate_card(by_word["staterevctrl"], "easy", now=t0, enable_fuzzing=False)
    assert db.rate_card(by_word["staterevexp"], "easy", now=t0, enable_fuzzing=False) == r_due
    assert fsrs.Card.from_dict(json.loads(db.card(by_word["staterevexp"])["fsrs_state_json"])).state == fsrs.State.Review
    # Relearning (easy -> Review, then again at due -> State.Relearning)
    rl_r_due = db.rate_card(by_word["staterelearnctrl"], "easy", now=t0, enable_fuzzing=False)
    assert db.rate_card(by_word["staterelearnexp"], "easy", now=t0, enable_fuzzing=False) == rl_r_due
    rl_due = db.rate_card(by_word["staterelearnctrl"], "again", now=rl_r_due, enable_fuzzing=False)
    assert db.rate_card(by_word["staterelearnexp"], "again", now=rl_r_due, enable_fuzzing=False) == rl_due
    assert fsrs.Card.from_dict(json.loads(db.card(by_word["staterelearnexp"])["fsrs_state_json"])).state == fsrs.State.Relearning

    for ctrl_w, exp_w, base_due in [
        ("statelearnctrl", "statelearnexp", l_due),
        ("staterevctrl", "staterevexp", r_due),
        ("staterelearnctrl", "staterelearnexp", rl_due),
    ]:
        early_ts = base_due - 10
        before_state = db.card(by_word[exp_w])["fsrs_state_json"]
        assert db.rate_card(by_word[exp_w], "again", now=early_ts, preserve_future_due=True) == base_due
        assert db.card(by_word[exp_w])["fsrs_state_json"] == before_state
        next_ctrl = db.rate_card(by_word[ctrl_w], "good", now=base_due, enable_fuzzing=False)
        next_exp = db.rate_card(by_word[exp_w], "good", now=base_due, enable_fuzzing=False)
        assert next_exp == next_ctrl

    # Atomic rollback for early practice inside an outer transaction (SAVEPOINT):
    # failing reviews insert rolls back cards update while preserving outer writes.
    target_id = by_word["staterevexp"]
    before_card = dict(db.card(target_id))
    before_count = db.conn.execute("SELECT COUNT(*) FROM reviews WHERE card_id=?", (target_id,)).fetchone()[0]
    db.conn.execute(
        """CREATE TEMP TRIGGER fail_early_review_insert
           BEFORE INSERT ON reviews
           BEGIN
               SELECT RAISE(ABORT, 'early write failure');
           END"""
    )
    db.conn.execute("BEGIN")
    db.conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('outer_keep','yes')")
    with pytest.raises(sqlite3.IntegrityError, match="early write failure"):
        db.rate_card(target_id, "again", now=before_card["due"] - 30, preserve_future_due=True)
    db.conn.execute("COMMIT")
    db.conn.execute("DROP TRIGGER temp.fail_early_review_insert")
    assert db.conn.execute("SELECT value FROM meta WHERE key='outer_keep'").fetchone()["value"] == "yes"
    after_card = dict(db.card(target_id))
    assert after_card == before_card
    assert db.conn.execute("SELECT COUNT(*) FROM reviews WHERE card_id=?", (target_id,)).fetchone()[0] == before_count
    db.close()
