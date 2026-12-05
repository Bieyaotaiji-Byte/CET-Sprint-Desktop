"""Daily planner and progress aggregation tests."""
from __future__ import annotations

from datetime import date

from cet_sprint.content import ensure_demo_content
from cet_sprint.scheduler import build_plan, day_bounds, day_key, item_is_complete, next_action
from cet_sprint.stats import progress_summary, recent_attempt_lines


def seed_cards(db):
    db.ingest_cards(
        "level\tword\tipa\tgloss_line\tsource\n"
        "CET6\tdueword\t\t到期待复习\t自编\n"
    )


def test_empty_profile_still_gets_one_action(db, tmp_path, demo_dir):
    plan = build_plan(db, "CET6", minutes=60, day=day_key(), now=0)
    assert plan[0]["kind"] == "library"
    assert plan[0]["minutes"] == 5
    assert db.get_plan(day_key()) is not None


def test_cet4_demo_plan_contains_all_four_skills(db, tmp_path, demo_dir):
    ensure_demo_content(db, tmp_path / "content", demo_dir)
    plan = build_plan(db, "CET4", minutes=90, day=day_key())
    kinds = {item["kind"] for item in plan}
    assert {"listening", "reading", "writing", "translation"} <= kinds


def test_demo_plan_contains_all_four_skills(db, tmp_path, demo_dir):
    ensure_demo_content(db, tmp_path / "content", demo_dir)
    seed_cards(db)
    plan = build_plan(db, "CET6", minutes=90, day=day_key())
    kinds = [item["kind"] for item in plan]
    assert "vocabulary" in kinds
    assert "listening" in kinds
    assert "reading" in kinds
    assert "writing" in kinds
    assert "translation" in kinds


def test_emergency_mode_keeps_plan_small(db, tmp_path, demo_dir):
    ensure_demo_content(db, tmp_path / "content", demo_dir)
    seed_cards(db)
    plan = build_plan(db, "CET6", minutes=15, day=day_key())
    assert {item["kind"] for item in plan} == {"vocabulary", "listening", "translation"}
    assert all(item["minutes"] <= 10 for item in plan if item["kind"] != "translation")


def test_item_completion_reads_reviews_and_attempts(db, tmp_path, demo_dir):
    ensure_demo_content(db, tmp_path / "content", demo_dir)
    day = day_key()
    begin, _ = day_bounds(day)
    seed_cards(db)
    card = db.cards("CET6", now=0)[0]
    db.rate_card(card["id"], "good", now=begin + 100)
    item = {"kind": "vocabulary", "material_id": ""}
    assert item_is_complete(db, item, day) is True

    material = db.list_materials(kind="reading")[0]
    attempt = db.create_attempt(material["id"], "reading", "strict", "CET6", 5)
    db.submit_attempt(
        attempt,
        [],
        score=3,
        total=5,
        duration_ms=1000,
        completed_at=begin + 500,
    )
    reading_item = {"kind": "reading", "material_id": material["id"]}
    assert item_is_complete(db, reading_item, day) is True
    assert item_is_complete(db, {"kind": "reading", "material_id": "nope"}, day) is False


def test_progress_summary_and_recent_lines(db, tmp_path, demo_dir):
    ensure_demo_content(db, tmp_path / "content", demo_dir)
    material = db.list_materials(kind="listening")[0]
    for mode, score in (("strict", 4), ("assisted", 2)):
        attempt = db.create_attempt(material["id"], "listening", mode, "CET6", 5)
        db.submit_attempt(attempt, [], score=score, total=5, duration_ms=1000)
    summary = progress_summary(db, "CET6")
    assert summary["completed"] == 2
    assert summary["independent"] == 1
    assert summary["assisted"] == 1
    assert summary["per_kind"]["listening"]["attempts"] == 2
    assert summary["per_kind"]["listening"]["accuracy"] == 0.6
    lines = recent_attempt_lines(db, "CET6")
    assert lines[0]["kind_label"] == "听力"
    assert lines[0]["result"] in {"2/5", "4/5"}
    assert next_action(db, "CET6")
