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
