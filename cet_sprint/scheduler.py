"""Daily planning and lightweight evidence-based scheduling."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import Any


def day_key(day: date | None = None) -> str:
    return (day or date.today()).isoformat()


def day_bounds(day: str) -> tuple[int, int]:
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=None)
    begin = int(start.timestamp())
    return begin, begin + 86400


def _material_candidates(db: Any, kind: str, level: str, limit: int = 6) -> list[Any]:
    materials = [
        row
        for row in db.list_materials(kind=kind, level=level)
        if row["content_json"] and '"legacy": true' not in row["content_json"]
    ]
    ranked = []
    for row in materials:
        last = db.latest_completed_attempt(row["id"])
        unfinished = db.unfinished_attempt(row["id"])
        rank = (0 if unfinished else 1) if unfinished else (2 if last is None else 3)
        stamp = int(last["completed_at"]) if last else 0
        ranked.append((rank, stamp, row))
    ranked.sort(key=lambda item: (item[0], item[1], item[2]["title"]))
    return [row for _, _, row in ranked[:limit]]


def build_plan(
    db: Any,
    level: str,
    minutes: int = 60,
    day: str | None = None,
    now: int | None = None,
) -> list[dict[str, Any]]:
    """Build a small, executable plan. Values are estimated practice defaults, not exam rules."""
    day = day or day_key()
    now = int(time.time()) if now is None else now
    minutes = max(15, min(180, int(minutes)))
    emergency = minutes < 25
    short = 25 <= minutes < 60
    candidates: dict[str, dict[str, Any]] = {}

    vocab = db.vocabulary_stats(level)
    if vocab["due"] or vocab["misses"]:
        count = vocab["due"] or vocab["misses"]
        candidates["vocabulary"] = {
            "id": f"vocab-{level}-{day}",
            "kind": "vocabulary",
            "title": f"到期词卡 {count} 张",
            "minutes": 5 if (emergency or short) else 10,
            "reason": "按到期顺序先回忆再揭晓" if vocab["due"] else "错词优先复盘",
            "material_id": "",
        }

    listening = _material_candidates(db, "listening", level)
    if listening:
        row = listening[0]
        last = db.latest_completed_attempt(row["id"])
        reason = "继续上次听力" if db.unfinished_attempt(row["id"]) else (
            "上次练过，换一段材料检验" if last else "新材料，先独立听一遍"
        )
        candidates["listening"] = {
            "id": f"listening-{row['id']}",
            "kind": "listening",
            "title": row["title"],
            "minutes": 8 if emergency else (15 if short else 20),
            "reason": reason,
            "material_id": row["id"],
            "mode": "assisted",
        }

    reading = _material_candidates(db, "reading", level)
    if reading:
        row = reading[0]
        reason = "左文右题，先独立作答" if not db.latest_completed_attempt(row["id"]) else "复习定位与错因"
        candidates["reading"] = {
            "id": f"reading-{row['id']}",
            "kind": "reading",
            "title": row["title"],
            "minutes": 10 if emergency else 15,
            "reason": reason,
            "material_id": row["id"],
            "mode": "assisted",
        }

    writing = _material_candidates(db, "writing", level)
    if writing:
        row = writing[0]
        candidates["writing"] = {
            "id": f"writing-{row['id']}",
            "kind": "writing",
            "title": row["title"],
            "minutes": 7 if emergency else (10 if short else 15),
            "reason": "先列两点提纲，再写短稿",
            "material_id": row["id"],
            "mode": "assisted",
        }

    translation = _material_candidates(db, "translation", level)
    if translation:
        row = translation[0]
        candidates["translation"] = {
            "id": f"translation-{row['id']}",
            "kind": "translation",
            "title": row["title"],
            "minutes": 10 if emergency else 15,
            "reason": "按段逐句对照练习" if emergency else "有时间再加练：先逐句对照",
            "material_id": row["id"],
            "mode": "assisted",
        }

    # Short budgets prioritize listening + writing; standard budgets keep the 4-skill core first
    # and include translation only when it fits inside the hard budget cap.
    order = (
        ("listening", "writing", "vocabulary", "reading", "translation")
        if (emergency or short)
        else ("vocabulary", "listening", "reading", "writing", "translation")
    )
    selected: list[dict[str, Any]] = []
    used = 0
    for kind in order:
        item = candidates.get(kind)
        if item is None:
            continue
        if used + item["minutes"] <= minutes:
            selected.append(item)
            used += item["minutes"]
    if not selected:
        # Brand-new profile: still give one concrete action within budget.
        selected.append(
            {
                "id": f"empty-{level}-{day}",
                "kind": "library",
                "title": "导入一份自己的材料",
                "minutes": 5,
                "reason": "资料库为空，先导入词表或听力包",
                "material_id": "",
            }
        )

    for item in selected:
        item["done"] = item_is_complete(db, item, day)
    db.save_plan(day, selected)
    return selected


def item_is_complete(db: Any, item: dict[str, Any], day: str) -> bool:
    begin, end = day_bounds(day)
    kind = item["kind"]
    if kind == "vocabulary":
        row = db.conn.execute(
            "SELECT COUNT(*) c FROM reviews WHERE reviewed>=? AND reviewed<?", (begin, end)
        ).fetchone()
        return row["c"] > 0
    if kind == "library":
        return False
    material_id = item.get("material_id")
    if not material_id:
        return False
    row = db.conn.execute(
        """SELECT COUNT(*) c FROM attempts WHERE material_id=? AND status='completed'
           AND completed_at>=? AND completed_at<?""",
        (material_id, begin, end),
    ).fetchone()
    return row["c"] > 0


def today_plan(db: Any, level: str, minutes: int = 60) -> list[dict[str, Any]]:
    return build_plan(db, level, minutes)


def next_action(db: Any, level: str) -> str:
    from .stats import progress_summary

    summary = progress_summary(db, level)
    if summary["completed"] == 0:
        return "先完成今天的第一项小任务"
    weakest = summary["weakest_kind"]
    if weakest:
        return f"下一步：补一组{summary['kind_label'].get(weakest, weakest)}，用新材料独立作答"
    if summary["due_cards"]:
        return f"下一步：复习 {summary['due_cards']} 张到期词卡"
    return "下一步：用一套新材料做独立复测"


def schedule_hint(minutes: int) -> str:
    minutes = max(15, min(180, int(minutes)))
    if minutes < 25:
        return "应急短练：优先听力与写作，总估时不超过预算（非全真模拟）。"
    if minutes < 60:
        return "短时聚焦：优先听力与写作，按余量补词卡或阅读，总估时不超预算。"
    if minutes < 75:
        return "标准分段：词卡、听力、阅读与写作合计约 60 分钟（训练估时，非全真模拟）。"
    return "标准分段：涵盖词卡、听力、阅读、写作与翻译（训练估时，非全真模拟）。"
