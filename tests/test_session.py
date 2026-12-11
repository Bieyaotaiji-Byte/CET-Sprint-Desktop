"""Practice session state machine tests."""
from __future__ import annotations

import json

import pytest

from cet_sprint.session import PracticeSession


def material():
    return {
        "id": "session-material",
        "material_type": "reading",
        "level": "CET6",
        "revision": "1",
        "questions": [
            {"id": "q1", "choices": ["a", "b"], "correct": 0},
            {"id": "q2", "choices": ["a", "b"], "correct": 1},
            {"id": "q3", "choices": ["a", "b"], "correct": 1},
        ],
    }


def test_session_select_save_resume_and_submit(db):
    session = PracticeSession(db, material(), mode="strict")
    session.select(0, 0)
    session.select(1, 0)
    session.set_position(1200)
    session.save()

    resumed = PracticeSession(db, material())
    assert resumed.resumed is True
    assert resumed.answers == {0: 0, 1: 0}
    assert resumed.position_ms == 1200
    assert resumed.mode == "strict"

    result = resumed.submit()
    assert result.score == 1.0
    assert result.total == 3
    assert result.wrong_questions == [1]
    answers = db.attempt_answers(resumed.attempt_id)
    assert [row["choice"] for row in answers] == [0, 0, None]
    assert [row["correct"] for row in answers] == [1, 0, 0]
    assert [row["flagged"] for row in answers] == [0, 0, 1]


def test_blank_answer_counts_as_wrong_and_submit_is_idempotent(db):
    session = PracticeSession(db, material(), resume=False)
    result = session.submit()
    assert result.score == 0
    assert result.wrong_questions == []
    with pytest.raises(ValueError):
        session.submit()


def test_unknown_question_and_choice_are_rejected(db):
    session = PracticeSession(db, material(), resume=False)
    with pytest.raises(ValueError):
        session.select(9, 0)
    with pytest.raises(ValueError):
        session.select(0, 9)


def test_text_submission_uses_rubric_average(db):
    writing = {
        "id": "essay-material",
        "material_type": "writing",
        "level": "CET6",
        "questions": [],
    }
    session = PracticeSession(db, writing, resume=False)
    session.set_text("A short essay draft.")
    result = session.submit_text({"任务完成": 4, "组织连贯": 4, "语言准确": 3})
    assert result.score == 3.67
    assert result.total == 3
    row = db.get_attempt(session.attempt_id)
    assert json.loads(row["draft_json"])["text"] == "A short essay draft."
    assert json.loads(row["assistance_json"])["rubric"]["语言准确"] == 3


def test_reopened_completed_attempt_is_not_reused(db):
    session = PracticeSession(db, material(), resume=False)
    session.submit()
    fresh = PracticeSession(db, material())
    assert fresh.attempt_id != session.attempt_id
    assert fresh.resumed is False


def test_writing_unrated_vs_zero_and_completed_rubric_update_isolation(db):
    from cet_sprint.stats import progress_summary, recent_attempt_lines

    writing_mat = {
        "id": "essay-unrated-test",
        "material_type": "writing",
        "level": "CET6",
        "title": "Essay Unrated Test",
        "questions": [],
    }
    trans_mat = {
        "id": "trans-keep-test",
        "material_type": "translation",
        "level": "CET6",
        "title": "Translation Keep Test",
        "questions": [],
    }
    db.upsert_material({**writing_mat, "kind": "original", "prompt": "Write.", "source": "t", "license": "t"})
    db.upsert_material({**trans_mat, "kind": "original", "source_text": "中文", "reference": "EN", "source": "t", "license": "t"})

    # Unrated writing submit stores score=None, total=0, rubric={}.
    sess = PracticeSession(db, writing_mat, mode="strict", resume=False)
    sess.set_text("Original essay paragraph.")
    res = sess.submit_text(None)
    assert res.score is None
    assert res.total == 0
    row = db.get_attempt(sess.attempt_id)
    assert row["score"] is None
    assert row["total"] == 0
    assert json.loads(row["draft_json"])["rubric"] == {}
    assert json.loads(row["assistance_json"])["rubric"] == {}
    orig_completed_at = row["completed_at"]

    # Stats & recent lines treat score=None as unrated (never 0).
    summary = progress_summary(db, "CET6")
    assert summary["per_kind"]["writing"]["attempts"] == 1
    assert summary["per_kind"]["writing"]["score"] is None
    lines = recent_attempt_lines(db, "CET6")
    assert lines[0]["result"] == "未自评"

    # Explicit all-zero rubric save stores 0.0 / total=3 distinct from NULL without changing text/completed_at.
    zero_rubric = {"任务完成": 0, "组织连贯": 0, "语言准确": 0}
    db.save_completed_rubric(sess.attempt_id, zero_rubric, score=0.0, total=3, material_id="essay-unrated-test")
    row_zero = db.get_attempt(sess.attempt_id)
    assert row_zero["score"] == 0.0
    assert row_zero["total"] == 3
    assert row_zero["completed_at"] == orig_completed_at
    assert json.loads(row_zero["draft_json"])["text"] == "Original essay paragraph."
    assert json.loads(row_zero["assistance_json"])["rubric"] == zero_rubric
    assert recent_attempt_lines(db, "CET6")[0]["result"] == "自评 0.0"

    # Repeated rubric save updates only rubric/score.
    updated_rubric = {"任务完成": 4, "组织连贯": 4, "语言准确": 5}
    db.save_completed_rubric(sess.attempt_id, updated_rubric, score=4.33, total=3, material_id="essay-unrated-test")
    row_upd = db.get_attempt(sess.attempt_id)
    assert row_upd["score"] == 4.33
    assert row_upd["completed_at"] == orig_completed_at
    assert json.loads(row_upd["draft_json"])["text"] == "Original essay paragraph."

    # Translation submit_text still works and cannot be modified by save_completed_rubric.
    t_sess = PracticeSession(db, trans_mat, mode="assisted", resume=False)
    t_sess.set_text("Translated sentence.")
    t_res = t_sess.submit_text({"信息完整": 4})
    assert t_res.score == 4.0 and t_res.total == 1
    with pytest.raises(ValueError, match="写作"):
        db.save_completed_rubric(t_sess.attempt_id, zero_rubric, score=0.0, total=3)

    # In-progress writing attempt and wrong material_id are rejected.
    draft_sess = PracticeSession(db, writing_mat, mode="strict", resume=False)
    with pytest.raises(ValueError, match="已提交写作"):
        db.save_completed_rubric(draft_sess.attempt_id, zero_rubric, score=0.0, total=3)
    with pytest.raises(ValueError, match="不匹配"):
        db.save_completed_rubric(sess.attempt_id, zero_rubric, score=0.0, total=3, material_id="other-id")


@pytest.mark.parametrize("kind", ["writing", "translation"])
@pytest.mark.parametrize(
    ("initial_rubric", "expected_score", "expected_total"),
    [
        (None, None, 0),
        ({"任务完成": 0, "组织连贯": 0, "语言准确": 0}, 0.0, 3),
        ({"任务完成": 4, "组织连贯": 4, "语言准确": 4}, 4.0, 3),
    ],
)
def test_submit_text_is_idempotent_across_repeat_and_reopen_same_attempt_id(
    db, kind, initial_rubric, expected_score, expected_total
):
    mat = {
        "id": f"{kind}-idempotent-{expected_score}",
        "material_type": kind,
        "level": "CET6",
        "title": "Idempotent Text Material",
        "questions": [],
    }
    sess = PracticeSession(db, mat, mode="assisted", resume=False)
    sess.set_text("First original submission.")
    first = sess.submit_text(initial_rubric)
    assert first.already_completed is False
    assert first.score == expected_score
    assert first.total == expected_total
    assert db.exposure_count(mat["id"]) == 1
    row_before = dict(db.get_attempt(sess.attempt_id))

    # 1) Second call on the same PracticeSession with a fabricated 5-point rubric: no side effects.
    second = sess.submit_text({"任务完成": 5, "组织连贯": 5, "语言准确": 5})
    assert second.attempt_id == sess.attempt_id
    assert second.already_completed is True
    assert second.score == expected_score
    assert second.total == expected_total
    assert db.exposure_count(mat["id"]) == 1
    assert dict(db.get_attempt(sess.attempt_id)) == row_before

    # 2) Reopen with the exact same completed attempt_id: must NOT create a new attempt ID or bump exposure.
    attempts_before = db.conn.execute("SELECT COUNT(*) FROM attempts WHERE material_id=?", (mat["id"],)).fetchone()[0]
    reopened = PracticeSession(db, mat, mode="assisted", attempt_id=sess.attempt_id)
    assert reopened.attempt_id == sess.attempt_id
    assert reopened.already_completed is True
    assert db.conn.execute("SELECT COUNT(*) FROM attempts WHERE material_id=?", (mat["id"],)).fetchone()[0] == attempts_before
    third = reopened.submit_text({"任务完成": 5})
    assert third.attempt_id == sess.attempt_id
    assert third.already_completed is True
    assert third.score == expected_score
    assert third.total == expected_total
    assert db.exposure_count(mat["id"]) == 1
    assert dict(db.get_attempt(sess.attempt_id)) == row_before

    # 3) A brand-new independent attempt for the same material still submits normally.
    fresh = PracticeSession(db, mat, mode="assisted", resume=False)
    assert fresh.attempt_id != sess.attempt_id
    fresh.set_text("Second independent submission.")
    fresh_res = fresh.submit_text({"任务完成": 3, "组织连贯": 3, "语言准确": 3})
    assert fresh_res.already_completed is False
    assert fresh_res.score == 3.0
    assert fresh_res.total == 3
    assert db.exposure_count(mat["id"]) == 2


def test_explicit_attempt_id_rejects_cross_material_wrong_kind_and_missing_id(db):
    mat_a = {
        "id": "writing-prompt-a",
        "material_type": "writing",
        "level": "CET6",
        "title": "Prompt A",
        "questions": [],
    }
    mat_b = {
        "id": "writing-prompt-b",
        "material_type": "writing",
        "level": "CET6",
        "title": "Prompt B",
        "questions": [],
    }
    trans_a = {
        "id": "writing-prompt-a",
        "material_type": "translation",
        "level": "CET6",
        "title": "Wrong Kind Same ID",
        "questions": [],
    }

    # Completed attempt (score=4.0) and unfinished draft on Prompt A.
    done_a = PracticeSession(db, mat_a, mode="assisted", resume=False)
    done_a.set_text("Prompt A completed essay.")
    done_a.submit_text({"任务完成": 4, "组织连贯": 4, "语言准确": 4})

    draft_a = PracticeSession(db, mat_a, mode="strict", resume=False)
    draft_a.set_text("Prompt A unfinished draft.")
    draft_a.save()

    attempts_before = db.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]

    # Cross-material completed ID, cross-material unfinished ID, wrong-kind ID, and nonexistent ID
    # must all fail without reading/restoring or creating any new attempt row.
    with pytest.raises(ValueError, match="不匹配"):
        PracticeSession(db, mat_b, attempt_id=done_a.attempt_id)
    with pytest.raises(ValueError, match="不匹配"):
        PracticeSession(db, mat_b, attempt_id=draft_a.attempt_id)
    with pytest.raises(ValueError, match="类型"):
        PracticeSession(db, trans_a, attempt_id=done_a.attempt_id)
    with pytest.raises(ValueError, match="不存在"):
        PracticeSession(db, mat_b, attempt_id="nonexistent-attempt-id")

    assert db.conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == attempts_before

    # Valid same-material unfinished resume & completed reopen still work cleanly.
    resumed_a = PracticeSession(db, mat_a, attempt_id=draft_a.attempt_id)
    assert resumed_a.attempt_id == draft_a.attempt_id
    assert resumed_a.mode == "strict"
    assert resumed_a.text == "Prompt A unfinished draft."
    assert resumed_a.already_completed is False

    reopened_done = PracticeSession(db, mat_a, attempt_id=done_a.attempt_id)
    assert reopened_done.attempt_id == done_a.attempt_id
    assert reopened_done.already_completed is True
    assert reopened_done.text == "Prompt A completed essay."

def test_restart_unfinished_attempt_is_atomic_isolated_and_preserves_history(db):
    import sqlite3

    mat_a = material()
    mat_a["id"] = "listen-set-a"
    mat_a["material_type"] = "listening"
    mat_b = material()
    mat_b["id"] = "listen-set-b"
    mat_b["material_type"] = "listening"

    # Seed a completed attempt with a wrong answer on set A.
    done = PracticeSession(db, mat_a, mode="assisted", resume=False)
    done.select(0, 0)
    done.select(1, 0)  # wrong (correct is 1)
    done.submit()
    completed_id = done.attempt_id
    db.set_error_cause(completed_id, "q2", "关键信息遗漏")

    # Seed unfinished drafts on both set A (strict) and set B (assisted).
    sess_a = PracticeSession(db, mat_a, mode="strict", resume=False)
    sess_a.select(0, 1)
    sess_a.set_position(52000)
    sess_a.mark_event("bookmark", {"ms": 15000})
    sess_a.save()
    old_a_id = sess_a.attempt_id

    sess_b = PracticeSession(db, mat_b, mode="assisted", resume=False)
    sess_b.select(0, 0)
    sess_b.set_position(31000)
    sess_b.save()
    b_id = sess_b.attempt_id

    # Cross-material attempt_id must be rejected without touching either material.
    with pytest.raises(ValueError, match="不匹配"):
        PracticeSession(db, mat_a, attempt_id=b_id)
    with pytest.raises(ValueError, match="不匹配"):
        db.save_draft(b_id, {"answers": {"0": 1}, "position_ms": 0}, material_id="listen-set-a")
    with pytest.raises(ValueError, match="不匹配"):
        db.restart_unfinished_attempt(
            material_id="listen-set-a",
            kind="listening",
            mode="strict",
            level="CET6",
            total=3,
            attempt_id=b_id,
        )
    assert json.loads(db.get_attempt(b_id)["draft_json"])["position_ms"] == 31000
    assert json.loads(db.get_attempt(old_a_id)["draft_json"])["position_ms"] == 52000

    # Atomic rollback: fail mid-transaction on INSERT via SQLite trigger.
    db.conn.execute(
        """CREATE TEMP TRIGGER fail_attempt_insert
           BEFORE INSERT ON attempts
           BEGIN
               SELECT RAISE(ABORT, 'simulated disk error');
           END"""
    )
    with pytest.raises(sqlite3.IntegrityError, match="simulated disk error"):
        sess_a.restart()
    db.conn.execute("DROP TRIGGER temp.fail_attempt_insert")

    # Old unfinished attempt and its events must be completely intact after rollback.
    still_a = db.unfinished_attempt("listen-set-a")
    assert still_a is not None and still_a["id"] == old_a_id
    assert json.loads(still_a["draft_json"])["position_ms"] == 52000
    assert db.conn.execute("SELECT COUNT(*) FROM events WHERE attempt_id=?", (old_a_id,)).fetchone()[0] == 1

    # Successful atomic restart preserves strict mode, completed history, wrong answers, and set B draft.
    fresh = sess_a.restart()
    assert fresh.attempt_id != old_a_id
    assert fresh.mode == "strict"
    assert fresh.answers == {}
    assert fresh.position_ms == 0
    assert db.get_attempt(old_a_id) is None
    assert db.conn.execute("SELECT COUNT(*) FROM events WHERE attempt_id=?", (old_a_id,)).fetchone()[0] == 0

    # Completed attempt & wrong answer on set A untouched.
    comp = db.get_attempt(completed_id)
    assert comp is not None and comp["status"] == "completed"
    comp_answers = {row["question_id"]: dict(row) for row in db.attempt_answers(completed_id)}
    assert comp_answers["q2"]["correct"] == 0
    assert comp_answers["q2"]["error_cause"] == "关键信息遗漏"

    # Set B draft untouched.
    still_b = db.unfinished_attempt("listen-set-b")
    assert still_b is not None and still_b["id"] == b_id
    assert json.loads(still_b["draft_json"])["position_ms"] == 31000


def test_restart_unfinished_attempt_inside_outer_transaction_rolls_back_only_itself(db):
    import sqlite3

    mat_a = material()
    mat_a["id"] = "listen-outer-tx"
    mat_a["material_type"] = "listening"

    sess = PracticeSession(db, mat_a, mode="strict", resume=False)
    sess.select(0, 1)
    sess.set_position(52000)
    sess.mark_event("bookmark", {"ms": 12000})
    sess.save()
    old_id = sess.attempt_id

    # Caller opens an outer transaction, performs an unrelated write, and installs
    # a BEFORE INSERT trigger that fails restart mid-way (after DELETE, before INSERT).
    db.conn.execute(
        """CREATE TEMP TRIGGER fail_outer_tx_insert
           BEFORE INSERT ON attempts
           BEGIN
               SELECT RAISE(ABORT, 'outer tx constraint');
           END"""
    )
    db.conn.execute("BEGIN")
    db.conn.execute("INSERT INTO meta(key,value) VALUES('outer_unrelated','kept')")
    with pytest.raises(sqlite3.IntegrityError, match="outer tx constraint"):
        sess.restart()
    # Outer transaction must still be open so caller controls COMMIT/ROLLBACK.
    assert db.conn.in_transaction
    db.conn.execute("COMMIT")
    db.conn.execute("DROP TRIGGER temp.fail_outer_tx_insert")

    # Caller's unrelated write committed, AND old 52s draft + its event survived intact.
    assert db.get_meta("outer_unrelated") == "kept"
    still = db.unfinished_attempt("listen-outer-tx")
    assert still is not None and still["id"] == old_id
    assert json.loads(still["draft_json"])["position_ms"] == 52000
    assert json.loads(still["draft_json"])["answers"] == {"0": 1}
    assert db.conn.execute("SELECT COUNT(*) FROM events WHERE attempt_id=?", (old_id,)).fetchone()[0] == 1
