"""Content pack validation and import.

Only original or user-supplied files are accepted. A pack is copied into the
application content directory before it is registered, so a later move of the
source file cannot silently break a saved attempt.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

AUDIO_EXTS = {".ogg", ".wav", ".mp3", ".m4a", ".flac", ".opus"}
SAFE_NAME = re.compile(r"[^/\\:\x00]+\Z")
SAFE_PARA = re.compile(r"[A-Za-z0-9_-]{1,40}\Z")
MAX_DURATION_MS = 3_600_000
END_MS_TOLERANCE = 250


class ContentError(ValueError):
    def __init__(self, message: str, field: str = "", path: str = ""):
        super().__init__(message)
        self.field = field
        self.path = path


def _read_json(path: Path, limit: int = 4 * 1024 * 1024) -> dict[str, Any]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ContentError("文件无法读取。", "path", str(path)) from exc
    if len(raw) > limit:
        raise ContentError(f"文件超过 {limit // (1024 * 1024)} MB 限制。", "path", str(path))
    try:
        obj = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ContentError("JSON 无法解析，请确认为 UTF-8。", "json", str(path)) from exc
    if not isinstance(obj, dict):
        raise ContentError("材料包顶层必须是对象。", "root", str(path))
    return obj


def _text(value: Any, field: str, limit: int, required: bool = True) -> str:
    if not isinstance(value, str):
        raise ContentError(f"{field} 必须是字符串。", field)
    text = value.strip()
    if required and not text:
        raise ContentError(f"{field} 不能为空。", field)
    if len(text) > limit:
        raise ContentError(f"{field} 超过 {limit} 字符。", field)
    return text


def _int(value: Any, field: str, minimum: int = 0, maximum: int = 10**9) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ContentError(f"{field} 必须是 {minimum}–{maximum} 的整数。", field)
    return value


def _level(value: Any) -> str:
    level = str(value or "").upper()
    if level not in {"CET4", "CET6"}:
        raise ContentError("level 必须是 CET4 或 CET6。", "level")
    return level


def _material_id(obj: dict[str, Any], kind: str) -> str:
    raw = str(obj.get("id") or "").strip()
    if raw:
        if not re.fullmatch(r"[A-Za-z0-9._-]{2,80}", raw):
            raise ContentError("id 只能包含字母、数字、点、下划线和短横线。", "id")
        return raw
    seed = f"{kind}:{obj.get('title','')}:{obj.get('level','')}".encode("utf-8")
    return f"{kind}-{hashlib.sha1(seed).hexdigest()[:12]}"


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(256 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _audio_meta(path: Path, raw: dict[str, Any]) -> tuple[Path, int]:
    name = _text(raw.get("audio"), "audio", 240)
    candidate = Path(name)
    if not SAFE_NAME.fullmatch(name) or candidate.suffix.lower() not in AUDIO_EXTS:
        raise ContentError("audio 必须是同目录下的单个音频文件名（ogg/wav/mp3/m4a/flac/opus）。", "audio")
    audio = (path.parent / candidate).resolve()
    if audio.parent != path.resolve().parent or not audio.is_file():
        raise ContentError("未找到音频，请把 JSON 与音频放在同一目录。", "audio", str(audio))
    try:
        size = audio.stat().st_size
    except OSError as exc:
        raise ContentError("音频无法读取。", "audio", str(audio)) from exc
    if not 0 < size <= 128 * 1024 * 1024:
        raise ContentError("音频为空或超过 128 MB。", "audio")
    return audio, size


def _time_span(item: dict[str, Any], field: str, duration_ms: int) -> tuple[int, int]:
    start = _int(item.get("start_ms"), f"{field}.start_ms", 0, MAX_DURATION_MS)
    end = _int(item.get("end_ms"), f"{field}.end_ms", 1, MAX_DURATION_MS)
    if start >= end:
        raise ContentError(f"{field} 的 start_ms 必须小于 end_ms。", field)
    if duration_ms > 0:
        if start >= duration_ms:
            raise ContentError(f"{field}.start_ms 超出音频时长（{duration_ms} ms）。", f"{field}.start_ms")
        if end > duration_ms + END_MS_TOLERANCE:
            raise ContentError(
                f"{field}.end_ms 超出音频时长（允许末尾偏差 {END_MS_TOLERANCE} ms）。",
                f"{field}.end_ms",
            )
    return start, end


def validate_listening(raw: dict[str, Any], path: Path) -> dict[str, Any]:
    schema = raw.get("schema")
    if schema not in (1, 2):
        raise ContentError("听力包 schema 必须是 1 或 2。", "schema")
    level = _level(raw.get("level") or ("CET6" if schema == 1 else ""))
    title = _text(raw.get("title"), "title", 160)
    material_id = _material_id(raw, "listening")
    audio, size = _audio_meta(path, raw)
    raw_duration = 0 if raw.get("duration_ms") is None else raw.get("duration_ms")
    duration = _int(raw_duration, "duration_ms", 0, MAX_DURATION_MS)
    full_transcript = ""
    segments: list[dict[str, Any]] = []
    if schema == 2:
        if raw.get("transcript") and not isinstance(raw.get("segments"), list):
            full_transcript = _text(raw.get("transcript"), "transcript", 64000)
        else:
            for index, segment in enumerate(raw.get("segments") or []):
                if not isinstance(segment, dict):
                    raise ContentError(f"segments[{index}] 必须是对象。", f"segments[{index}]")
                start, end = _time_span(segment, f"segments[{index}]", duration)
                text = _text(segment.get("text"), f"segments[{index}].text", 4000)
                segments.append({"start_ms": start, "end_ms": end, "text": text})
            if segments:
                segments.sort(key=lambda item: item["start_ms"])
                full_transcript = " ".join(item["text"] for item in segments)
    else:
        full_transcript = _text(raw.get("transcript"), "transcript", 64000)

    questions = _validate_questions(raw.get("questions"), allow_hints=True)
    for index, question in enumerate(questions):
        for hint_index, hint in enumerate(question.get("hints", [])):
            hint_field = f"questions[{index}].hints[{hint_index}]"
            if not isinstance(hint, dict):
                raise ContentError(f"{hint_field} 必须是对象。", hint_field)
            choice = _int(hint.get("choice"), f"{hint_field}.choice", 0, len(question["choices"]) - 1)
            hint["text"] = _text(hint.get("text"), f"{hint_field}.text", 200)
            hint["kind"] = "synonym" if hint.get("kind") == "synonym" else "keyword"
            hint["choice"] = choice
            cue = _text(hint.get("cue"), f"{hint_field}.cue", 200, required=False)
            if cue:
                hint["cue"] = cue
            else:
                hint.pop("cue", None)
            if hint.get("start_ms") is not None or hint.get("end_ms") is not None:
                hint["start_ms"], hint["end_ms"] = _time_span(hint, hint_field, duration)
            else:
                hint.pop("start_ms", None)
                hint.pop("end_ms", None)
        evidence: list[dict[str, Any]] = []
        for ev_index, item in enumerate(question.get("evidence") or []):
            ev_field = f"questions[{index}].evidence[{ev_index}]"
            if not isinstance(item, dict):
                raise ContentError(f"{ev_field} 必须是对象。", ev_field)
            start, end = _time_span(item, ev_field, duration)
            evidence.append({"start_ms": start, "end_ms": end, "quote": str(item.get("quote") or "")[:600]})
        question["evidence"] = evidence

    return {
        "schema": 2,
        "id": material_id,
        "kind": "original" if raw.get("kind") == "original" else "imported",
        "material_type": "listening",
        "level": level,
        "title": title,
        "source": str(raw.get("source") or ("原创示范" if schema == 1 and raw.get("kind") == "original" else "本地导入"))[:250],
        "license": str(raw.get("license") or "未声明")[:250],
        "revision": str(raw.get("revision") or "1")[:40],
        "audio_name": audio.name,
        "audio_path": str(audio),
        "audio_bytes": size,
        "audio_hash": _hash_file(audio),
        "duration_ms": int(raw.get("duration_ms", 0) or 0),
        "segments": segments,
        "transcript": full_transcript,
        "questions": questions,
        "path": str(path),
        "source_schema": schema,
    }


def _validate_questions(value: Any, allow_hints: bool = False) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not 1 <= len(value) <= 50:
        raise ContentError("questions 必须是 1–50 题的数组。", "questions")
    out: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ContentError(f"questions[{index}] 必须是对象。", f"questions[{index}]")
        choices_raw = item.get("choices")
        if not isinstance(choices_raw, list) or not 2 <= len(choices_raw) <= 5:
            raise ContentError(f"questions[{index}] 需要 2–5 个选项。", f"questions[{index}].choices")
        choices = [_text(choice, f"questions[{index}].choice", 700) for choice in choices_raw]
        if len({choice.casefold() for choice in choices}) != len(choices):
            raise ContentError(f"questions[{index}] 有重复选项。", f"questions[{index}].choices")
        correct = _int(item.get("correct"), f"questions[{index}].correct", 0, len(choices) - 1)
        prompt = _text(item.get("prompt"), f"questions[{index}].prompt", 1800)
        explanation = str(item.get("explanation") or "").strip()[:3000]
        question = {
            "id": str(item.get("id") or f"q{index + 1}"),
            "ordinal": index,
            "type": str(item.get("type") or "choice"),
            "prompt": prompt,
            "choices": choices,
            "correct": correct,
            "explanation": explanation,
            "hints": item.get("hints") if allow_hints and isinstance(item.get("hints"), list) else [],
            "evidence": item.get("evidence") if isinstance(item.get("evidence"), list) else [],
        }
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", question["id"]):
            raise ContentError(f"questions[{index}].id 含非法字符。", f"questions[{index}].id")
        out.append(question)
    ids = [question["id"] for question in out]
    if len(set(ids)) != len(ids):
        raise ContentError("题目 id 重复。", "questions")
    return out


def validate_reading(raw: dict[str, Any], path: Path) -> dict[str, Any]:
    if raw.get("schema") not in (1, 2):
        raise ContentError("阅读包 schema 必须是 1 或 2。", "schema")
    level = _level(raw.get("level"))
    title = _text(raw.get("title"), "title", 160)
    material_id = _material_id(raw, "reading")
    passage = raw.get("passage")
    paragraphs: list[dict[str, str]] = []
    if isinstance(passage, str):
        parts = [part.strip() for part in re.split(r"\n\s*\n", passage) if part.strip()]
        paragraphs = [{"id": f"p{i + 1}", "text": part} for i, part in enumerate(parts)]
    elif isinstance(passage, dict):
        raw_paragraphs = passage.get("paragraphs")
        if not isinstance(raw_paragraphs, list) or not 1 <= len(raw_paragraphs) <= 60:
            raise ContentError("passage.paragraphs 必须是 1–60 段的数组。", "passage.paragraphs")
        for index, para in enumerate(raw_paragraphs):
            if not isinstance(para, dict):
                raise ContentError(f"passage.paragraphs[{index}] 必须是对象。", "paragraphs")
            pid = str(para.get("id") or f"p{index + 1}")
            if not SAFE_PARA.fullmatch(pid):
                raise ContentError("段落 id 只能包含字母、数字、下划线和短横线。", "paragraphs")
            paragraphs.append({"id": pid, "text": _text(para.get("text"), f"passage.paragraphs[{index}].text", 6000)})
        ids = [para["id"] for para in paragraphs]
        if len(set(ids)) != len(ids):
            raise ContentError("段落 id 重复。", "passage.paragraphs")
    else:
        raise ContentError("passage 必须是字符串或含 paragraphs 的对象。", "passage")
    questions = _validate_questions(raw.get("questions"))
    for index, question in enumerate(questions):
        evidence = []
        for ev in question["evidence"]:
            if isinstance(ev, str):
                ev = {"paragraph": ev}
            if not isinstance(ev, dict):
                raise ContentError(f"questions[{index}].evidence 格式不正确。", "evidence")
            para_id = str(ev.get("paragraph") or "")
            if para_id not in {para["id"] for para in paragraphs}:
                raise ContentError(f"questions[{index}] 引用不存在的段落 {para_id}。", "evidence")
            evidence.append({"paragraph": para_id, "quote": str(ev.get("quote") or "")[:600]})
        question["evidence"] = evidence
    return {
        "schema": 2,
        "id": material_id,
        "kind": "original" if raw.get("kind") == "original" else "imported",
        "material_type": "reading",
        "level": level,
        "title": title,
        "source": str(raw.get("source") or "本地导入")[:250],
        "license": str(raw.get("license") or "未声明")[:250],
        "revision": str(raw.get("revision") or "1")[:40],
        "paragraphs": paragraphs,
        "questions": questions,
        "path": str(path),
        "source_schema": raw.get("schema"),
    }


def validate_writing(raw: dict[str, Any], path: Path) -> dict[str, Any]:
    level = _level(raw.get("level"))
    material_id = _material_id(raw, "writing")
    prompt = _text(raw.get("prompt"), "prompt", 4000)
    outline = raw.get("outline") or []
    if not isinstance(outline, list) or len(outline) > 12:
        raise ContentError("outline 必须是最多 12 项的数组。", "outline")
    rubric = raw.get("rubric") or ["任务完成", "组织连贯", "语言准确"]
    if not isinstance(rubric, list) or not 1 <= len(rubric) <= 8:
        raise ContentError("rubric 必须是 1–8 项的数组。", "rubric")
    raw_starter = raw.get("starter_sentence")
    starter_sentence = ""
    if raw_starter is not None:
        starter_sentence = _text(raw_starter, "starter_sentence", 600, required=False)
    out = {
        "schema": 2,
        "id": material_id,
        "kind": "original" if raw.get("kind") == "original" else "imported",
        "material_type": "writing",
        "level": level,
        "title": _text(raw.get("title"), "title", 160),
        "prompt": prompt,
        "minutes": _int(raw.get("minutes", 30), "minutes", 5, 90),
        "min_words": _int(raw.get("min_words", 120), "min_words", 30, 500),
        "outline": [str(item)[:300] for item in outline],
        "rubric": [str(item)[:120] for item in rubric],
        "sample": str(raw.get("sample") or "")[:6000],
        "source": str(raw.get("source") or "本地导入")[:250],
        "license": str(raw.get("license") or "未声明")[:250],
        "path": str(path),
    }
    if starter_sentence:
        out["starter_sentence"] = starter_sentence
    return out


def validate_translation(raw: dict[str, Any], path: Path) -> dict[str, Any]:
    level = _level(raw.get("level"))
    material_id = _material_id(raw, "translation")
    points = raw.get("points") or []
    if not isinstance(points, list) or len(points) > 20:
        raise ContentError("points 必须是最多 20 项的数组。", "points")
    return {
        "schema": 2,
        "id": material_id,
        "kind": "original" if raw.get("kind") == "original" else "imported",
        "material_type": "translation",
        "level": level,
        "title": _text(raw.get("title"), "title", 160),
        "source_text": _text(raw.get("source_text"), "source_text", 3000),
        "reference": _text(raw.get("reference"), "reference", 4000),
        "points": [str(item)[:200] for item in points],
        "minutes": _int(raw.get("minutes", 30), "minutes", 5, 60),
        "source": str(raw.get("source") or "本地导入")[:250],
        "license": str(raw.get("license") or "未声明")[:250],
        "path": str(path),
    }


def _canonical(material: dict[str, Any]) -> bytes:
    payload = {key: value for key, value in material.items() if key not in {"content_hash"}}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def import_material(
    db: Any,
    content_dir: str | Path,
    source: str | Path,
    material_type: str,
    copy_json: bool = True,
) -> dict[str, Any]:
    """Validate, copy and register one material. Returns the normalized dict."""
    source = Path(source)
    raw = _read_json(source)
    content_dir = Path(content_dir)
    content_dir.mkdir(parents=True, exist_ok=True)
    if material_type == "listening":
        material = validate_listening(raw, source)
    elif material_type == "reading":
        material = validate_reading(raw, source)
    elif material_type == "writing":
        material = validate_writing(raw, source)
    elif material_type == "translation":
        material = validate_translation(raw, source)
    else:
        raise ContentError("未知材料类型。", "material_type")
    target_dir = content_dir / material["id"]
    target_dir.mkdir(parents=True, exist_ok=True)
    if material_type == "listening":
        audio = Path(material["audio_path"])
        target_audio = target_dir / audio.name
        if audio.resolve() != target_audio.resolve():
            shutil.copy2(audio, target_audio)
        material["audio_path"] = str(target_audio)
    if copy_json:
        target_json = target_dir / source.name
        if source.resolve() != target_json.resolve():
            shutil.copy2(source, target_json)
        material["path"] = str(target_json)
    material["content_hash"] = hashlib.sha256(_canonical(material)).hexdigest()
    db.upsert_material(material)
    return material


def material_from_db(db: Any, material_id: str) -> dict[str, Any]:
    row = db.get_material(material_id)
    if row is None:
        raise KeyError(material_id)
    material = json.loads(row["content_json"])
    material.setdefault("material_type", row["kind"])
    material.setdefault("audio_path", row["audio_path"])
    material.setdefault("duration_ms", row["duration_ms"])
    material["db"] = {"created_at": row["created_at"], "updated_at": row["updated_at"]}
    return material


def ensure_demo_content(db: Any, content_dir: str | Path, demo_root: str | Path) -> int:
    """Register bundled original demo packs once. Returns number imported."""
    demo_root = Path(demo_root)
    content_dir = Path(content_dir)
    imported = 0
    specs = [
        ("listening-demo.json", "listening"),
        ("reading-demo.json", "reading"),
        ("writing-demo.json", "writing"),
        ("translation-demo.json", "translation"),
        ("listening4-demo.json", "listening"),
        ("reading4-demo.json", "reading"),
        ("writing4-demo.json", "writing"),
        ("translation4-demo.json", "translation"),
    ]
    for filename, material_type in specs:
        path = demo_root / filename
        if not path.is_file():
            continue
        raw = _read_json(path)
        existing = db.get_material(str(raw.get("id") or ""))
        if existing and existing["content_hash"] == db.get_setting(f"demo.hash.{raw.get('id')}", ""):
            continue
        material = import_material(db, content_dir, path, material_type)
        db.set_setting(f"demo.hash.{material['id']}", material["content_hash"])
        imported += 1
    return imported
