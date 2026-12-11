"""Learning progress aggregation for the progress page."""
from __future__ import annotations

import time
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

KIND_LABELS = {
    "listening": "听力",
    "reading": "阅读",
    "writing": "写作",
    "translation": "翻译",
    "vocabulary": "词汇",
}


def progress_summary(db: Any, level: str) -> dict[str, Any]:
    now = int(time.time())
    rows = db.conn.execute(
        """SELECT * FROM attempts WHERE level=? AND status='completed'
           ORDER BY completed_at DESC""",
        (level,),
    ).fetchall()
    completed = len(rows)
    independent = [row for row in rows if row["mode"] in {"strict", "free"}]
    assisted = [row for row in rows if row["mode"] not in {"strict", "free", "legacy"}]
    per_kind: dict[str, dict[str, Any]] = {}
    for kind in ("listening", "reading", "writing", "translation"):
        subset = [row for row in rows if row["kind"] == kind]
        total = sum(int(row["total"] or 0) for row in subset)
        if kind in {"listening", "reading"}:
            score: float | None = round(sum(float(row["score"] or 0) for row in subset), 2)
            accuracy = round(score / total, 3) if total else 0.0
        else:
            rated = [float(row["score"]) for row in subset if row["score"] is not None]
            score = round(sum(rated) / len(rated), 2) if rated else None
            accuracy = 0.0
        per_kind[kind] = {
            "attempts": len(subset),
            "total": total,
            "score": score,
            "accuracy": accuracy,
        }
    candidates = [
        (kind, value["accuracy"])
        for kind, value in per_kind.items()
        if kind in {"listening", "reading"} and value["attempts"] >= 2
    ]
    weakest = min(candidates, key=lambda item: item[1])[0] if candidates else ""
    daily: list[dict[str, Any]] = []
    for offset in range(13, -1, -1):
        day = date.today() - timedelta(days=offset)
        begin = int(time.mktime(day.timetuple()))
        end = begin + 86400
        count = db.conn.execute(
            """SELECT COUNT(*) c FROM attempts WHERE level=? AND status='completed'
               AND completed_at>=? AND completed_at<?""",
            (level, begin, end),
        ).fetchone()["c"]
        daily.append({"day": day.isoformat(), "count": count})
    streak = 0
    for offset in range(60):
        day = date.today() - timedelta(days=offset)
        begin = int(time.mktime(day.timetuple()))
        if db.conn.execute(
            "SELECT COUNT(*) c FROM attempts WHERE level=? AND status='completed' AND completed_at>=? AND completed_at<?",
            (level, begin, begin + 86400),
        ).fetchone()["c"]:
            streak += 1
        elif offset > 0:
            break
    vocab = db.vocabulary_stats(level)
    return {
        "completed": completed,
        "independent": len(independent),
        "assisted": len(assisted),
        "per_kind": per_kind,
        "weakest_kind": weakest,
        "kind_label": KIND_LABELS,
        "due_cards": vocab["due"],
        "total_cards": vocab["total"],
        "daily": daily,
        "streak": streak,
        "recent": rows[:12],
        "now": now,
    }


def recent_attempt_lines(db: Any, level: str, limit: int = 8) -> list[dict[str, Any]]:
    rows = db.attempt_history(level=level, limit=limit)
    out = []
    for row in rows:
        material = db.get_material(row["material_id"])
        title = material["title"] if material else "已移除材料"
        if row["kind"] in {"listening", "reading"}:
            result = f"{int(row['score'] or 0)}/{int(row['total'] or 0)}"
        elif row["score"] is None:
            result = "未自评"
        else:
            result = f"自评 {float(row['score']):.1f}"
        out.append(
            {
                "id": row["id"],
                "kind": row["kind"],
                "kind_label": KIND_LABELS.get(row["kind"], row["kind"]),
                "title": title,
                "result": result,
                "mode": row["mode"],
                "completed_at": row["completed_at"],
            }
        )
    return out


def weak_question_kinds(db: Any, level: str) -> dict[str, int]:
    rows = db.conn.execute(
        """SELECT m.kind, COUNT(*) c FROM attempt_answers aa
           JOIN attempts a ON a.id=aa.attempt_id
           JOIN materials m ON m.id=a.material_id
           WHERE a.level=? AND a.status='completed' AND aa.correct=0
           GROUP BY m.kind""",
        (level,),
    ).fetchall()
    return {row["kind"]: row["c"] for row in rows}
