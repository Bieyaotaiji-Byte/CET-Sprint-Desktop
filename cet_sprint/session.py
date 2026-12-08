"""Practice session state machine shared by listening, reading and writing."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SubmitResult:
    attempt_id: str
    score: float | None
    total: int
    wrong_questions: list[int] = field(default_factory=list)
    answers: list[dict[str, Any]] = field(default_factory=list)
    already_completed: bool = False


class PracticeSession:
    """One in-progress attempt.

    The state is persisted after every answer and on a timer by the UI. A
    reopened attempt restores choices, playback position and an essay draft.
    Submission is idempotent: a second call returns the same stored result.
    """

    def __init__(
        self,
        db: Any,
        material: dict[str, Any],
        mode: str = "assisted",
        resume: bool = True,
        attempt_id: str | None = None,
    ):
        self.db = db
        self.material = material
        self.material_id = material["id"]
        self.kind = material.get("material_type", "listening")
        self.level = material.get("level", "CET6")
        self.mode = mode
        self.answers: dict[int, int] = {}
        self.text = ""
        self.position_ms = 0
        self.current_index = 0
        self.started_at = int(time.time())
        self.resumed = False
        self.already_completed = False
        self.assistance: dict[str, Any] = {"mode": mode}
        self._questions = list(material.get("questions", []))
        if attempt_id is not None:
            row = db.get_attempt_for_material(attempt_id, self.material_id, kind=self.kind)
            if row["status"] == "in_progress":
                self.attempt_id = row["id"]
                self.mode = row["mode"]
                self.started_at = int(row["started_at"])
                self.resumed = True
                self._restore(row["draft_json"], row["assistance_json"])
            elif row["status"] == "completed":
                self.attempt_id = row["id"]
                self.mode = row["mode"]
                self.started_at = int(row["started_at"])
                self.resumed = True
                self.already_completed = True
                self._restore(row["draft_json"], row["assistance_json"])
            else:
                raise ValueError("答题会话状态无效")
        else:
            row = db.unfinished_attempt(self.material_id) if resume else None
            if row is not None and row["status"] == "in_progress":
                self.attempt_id = row["id"]
                self.mode = row["mode"]
                self.started_at = int(row["started_at"])
                self.resumed = True
                self._restore(row["draft_json"], row["assistance_json"])
            else:
                self.attempt_id = db.create_attempt(
                    material_id=self.material_id,
                    kind=self.kind,
                    mode=mode,
                    level=self.level,
                    total=len(self._questions),
                    revision=str(material.get("revision", "")),
                    assistance=self.assistance,
                )

    def _restore(self, draft_json: str, assistance_json: str) -> None:
        try:
            draft = json.loads(draft_json or "{}")
        except ValueError:
            draft = {}
        for key, value in (draft.get("answers") or {}).items():
            if isinstance(value, int) and 0 <= int(key) < len(self._questions):
                self.answers[int(key)] = value
        self.position_ms = int(draft.get("position_ms", 0) or 0)
        self.text = str(draft.get("text", "") or "")
        self.current_index = int(draft.get("current_index", 0) or 0)
        try:
            stored_assistance = json.loads(assistance_json or "{}")
        except ValueError:
            stored_assistance = {}
        if isinstance(stored_assistance, dict):
            self.assistance.update(stored_assistance)

    # ------------------------------------------------------------------ state
    def elapsed_ms(self) -> int:
        return max(0, int((time.time() - self.started_at) * 1000))

    def select(self, index: int, choice: int | None) -> None:
        if not 0 <= index < len(self._questions):
            raise ValueError("题目不存在")
        if choice is None:
            self.answers.pop(index, None)
            return
        if not 0 <= choice < len(self._questions[index]["choices"]):
            raise ValueError("选项不存在")
        self.answers[index] = choice

    def answered_count(self) -> int:
        return len(self.answers)

    def unanswered(self) -> list[int]:
        return [index + 1 for index in range(len(self._questions)) if index not in self.answers]

    def set_text(self, text: str) -> None:
        self.text = text[:20000]

    def set_position(self, position_ms: int) -> None:
        self.position_ms = max(0, int(position_ms))

    def mark_event(self, kind: str, payload: dict[str, Any] | None = None) -> None:
        self.db.add_event(self.attempt_id, kind, payload or {})

    def save(self, assistance: dict[str, Any] | None = None) -> None:
        if assistance is not None:
            self.assistance.update(assistance)
        self.db.save_draft(
            self.attempt_id,
            {
                "answers": {str(key): value for key, value in self.answers.items()},
                "position_ms": self.position_ms,
                "text": self.text,
                "current_index": self.current_index,
            },
            assistance=self.assistance,
            elapsed_ms=self.elapsed_ms(),
            material_id=self.material_id,
        )

    def restart(self) -> "PracticeSession":
        """Atomically replace this unfinished attempt with a fresh one in the same mode."""
        if self.already_completed:
            raise ValueError("已交卷的练习不能重做草稿")
        fresh_assistance: dict[str, Any] = {"mode": self.mode}
        new_attempt_id = self.db.restart_unfinished_attempt(
            material_id=self.material_id,
            kind=self.kind,
            mode=self.mode,
            level=self.level,
            total=len(self._questions),
            revision=str(self.material.get("revision", "")),
            assistance=fresh_assistance,
            attempt_id=self.attempt_id,
        )
        return PracticeSession(
            self.db,
            self.material,
            mode=self.mode,
            resume=False,
            attempt_id=new_attempt_id,
        )

    # ----------------------------------------------------------------- submit
    def submit(self) -> SubmitResult:
        if self.already_completed:
            raise ValueError("会话已交卷")
        existing = self.db.get_attempt(self.attempt_id)
        if existing is not None and existing["status"] == "completed":
            self.already_completed = True
            return self._result_from_row(existing, already_completed=True)
        answers: list[dict[str, Any]] = []
        wrong: list[int] = []
        correct_count = 0
        for index, question in enumerate(self._questions):
            choice = self.answers.get(index)
            is_correct = choice is not None and choice == question["correct"]
            if is_correct:
                correct_count += 1
            elif choice is not None:
                wrong.append(index)
            answers.append(
                {
                    "question_id": question["id"],
                    "ordinal": index,
                    "choice": choice,
                    "correct": int(is_correct),
                    "flagged": int(choice is None),
                }
            )
        self.db.submit_attempt(
            self.attempt_id,
            answers,
            score=correct_count,
            total=len(self._questions),
            duration_ms=self.elapsed_ms(),
            assistance=self.assistance,
        )
        self.db.record_exposure(self.material_id, kind="attempt")
        self.db.add_event(
            self.attempt_id,
            "submit",
            {"score": correct_count, "total": len(self._questions), "mode": self.mode},
        )
        self.already_completed = True
        return SubmitResult(
            self.attempt_id,
            float(correct_count),
            len(self._questions),
            wrong,
            answers,
        )

    def submit_text(self, rubric_scores: dict[str, int] | None = None) -> SubmitResult:
        """Idempotently submit an essay or translation. Unrated submits store score=None, total=0."""
        existing = self.db.get_attempt(self.attempt_id)
        if existing is not None and existing["status"] == "completed":
            self.already_completed = True
            return self._result_from_row(existing, already_completed=True)
        if self.already_completed:
            raise ValueError("会话已交卷")
        scores = {str(k): int(v) for k, v in (rubric_scores or {}).items() if v is not None}
        if scores:
            score: float | None = round(sum(scores.values()) / len(scores), 2)
            total = len(scores)
        else:
            score = None
            total = 0
        self.db.save_draft(
            self.attempt_id,
            {"answers": {}, "position_ms": 0, "text": self.text, "rubric": scores},
            assistance=self.assistance,
            elapsed_ms=self.elapsed_ms(),
        )
        submitted = self.db.submit_attempt(
            self.attempt_id,
            [],
            score=score,
            total=total,
            duration_ms=self.elapsed_ms(),
            assistance={**self.assistance, "rubric": scores},
        )
        if not submitted:
            existing = self.db.get_attempt(self.attempt_id)
            self.already_completed = True
            return self._result_from_row(existing, already_completed=True)
        self.db.record_exposure(self.material_id, kind="attempt")
        self.already_completed = True
        return SubmitResult(self.attempt_id, score, total, [], [])

    def _result_from_row(self, row: Any, already_completed: bool = False) -> SubmitResult:
        answers = [dict(answer) for answer in self.db.attempt_answers(self.attempt_id)]
        wrong = [int(answer["ordinal"]) for answer in answers if not answer["correct"]]
        stored_score = None if row["score"] is None else float(row["score"])
        return SubmitResult(
            self.attempt_id,
            stored_score,
            int(row["total"] or 0),
            wrong,
            answers,
            already_completed=True,
        )

    # ----------------------------------------------------------------- review
    def review_answers(self) -> dict[int, dict[str, Any]]:
        return {
            int(answer["ordinal"]): dict(answer)
            for answer in self.db.attempt_answers(self.attempt_id)
        }
