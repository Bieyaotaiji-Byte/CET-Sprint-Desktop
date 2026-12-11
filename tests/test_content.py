"""Content pack validation and import tests."""
from __future__ import annotations

import json
import shutil

import pytest

from cet_sprint.content import (
    ContentError,
    ensure_demo_content,
    import_material,
    material_from_db,
    validate_listening,
    validate_reading,
    validate_translation,
    validate_writing,
)


def load(demo_dir, name):
    return json.loads((demo_dir / name).read_text(encoding="utf-8"))


def test_all_bundled_demo_packs_are_valid(demo_dir):
    listening = validate_listening(load(demo_dir, "listening-demo.json"), demo_dir / "listening-demo.json")
    reading = validate_reading(load(demo_dir, "reading-demo.json"), demo_dir / "reading-demo.json")
    writing = validate_writing(load(demo_dir, "writing-demo.json"), demo_dir / "writing-demo.json")
    translation = validate_translation(load(demo_dir, "translation-demo.json"), demo_dir / "translation-demo.json")

    assert listening["duration_ms"] > 0
    assert len(listening["segments"]) == 8
    assert len(listening["questions"]) == 5
    assert all(question["hints"] for question in listening["questions"])
    assert listening["questions"][1]["hints"][0]["cue"] == "two to four degrees"
    assert len(reading["paragraphs"]) == 5
    assert len(reading["questions"]) == 5
    assert writing["min_words"] == 150
    assert translation["source_text"].startswith("近年来")


def test_import_copies_audio_and_registers_material(db, tmp_path, demo_dir):
    content_dir = tmp_path / "content"
    material = import_material(db, content_dir, demo_dir / "listening-demo.json", "listening")
    assert material["audio_path"].startswith(str(content_dir))
    assert (content_dir / material["id"] / "listening-demo.wav").is_file()
    row = db.get_material(material["id"])
    assert row is not None
    assert row["kind"] == "listening"
    assert json.loads(row["content_json"])["id"] == material["id"]
    restored = material_from_db(db, material["id"])
    assert restored["questions"][0]["correct"] == 1


def test_ensure_demo_content_is_idempotent(db, tmp_path, demo_dir):
    content_dir = tmp_path / "content"
    assert ensure_demo_content(db, content_dir, demo_dir) == 8
    assert ensure_demo_content(db, content_dir, demo_dir) == 0
    rows = db.list_materials()
    assert {row["kind"] for row in rows} == {"listening", "reading", "writing", "translation"}


def test_missing_audio_is_rejected(tmp_path, demo_dir):
    pack = load(demo_dir, "listening-demo.json")
    broken = tmp_path / "listening-demo.json"
    broken.write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ContentError) as exc:
        validate_listening(pack, broken)
    assert exc.value.field == "audio"


def test_reading_with_missing_evidence_paragraph_is_rejected(demo_dir):
    pack = load(demo_dir, "reading-demo.json")
    pack["questions"][0]["evidence"] = [{"paragraph": "p99"}]
    with pytest.raises(ContentError) as exc:
        validate_reading(pack, demo_dir / "reading-demo.json")
    assert exc.value.field == "evidence"


def test_duplicate_choices_are_rejected(demo_dir):
    pack = load(demo_dir, "reading-demo.json")
    pack["questions"][0]["choices"][1] = pack["questions"][0]["choices"][0]
    with pytest.raises(ContentError):
        validate_reading(pack, demo_dir / "reading-demo.json")


def test_shared_demo_audio_is_not_mutated(db, tmp_path, demo_dir):
    before = (demo_dir / "listening-demo.wav").read_bytes()
    import_material(db, tmp_path / "content", demo_dir / "listening-demo.json", "listening")
    assert (demo_dir / "listening-demo.wav").read_bytes() == before


def _make_2s_wav(path):
    import wave

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x00\x00" * (8000 * 2))


def test_listening_interval_bounds_validation_on_2s_synthetic_wav(tmp_path):
    wav = tmp_path / "short-2s.wav"
    _make_2s_wav(wav)
    pack_path = tmp_path / "pack.json"

    def base_pack(**overrides):
        pack = {
            "schema": 2,
            "id": "synth-2s",
            "level": "CET6",
            "title": "Synthetic 2s Listening",
            "audio": "short-2s.wav",
            "duration_ms": 2000,
            "segments": [
                {"start_ms": 0, "end_ms": 1000, "text": "Zero point line."},
                {"start_ms": 1000, "end_ms": 2250, "text": "End tolerance line."},
            ],
            "questions": [
                {
                    "id": "q1",
                    "prompt": "What is stated?",
                    "choices": ["Option A", "Option B"],
                    "correct": 0,
                    "evidence": [{"start_ms": 0, "end_ms": 2000, "quote": "Zero point line."}],
                    "hints": [{"start_ms": 0, "end_ms": 2250, "choice": 0, "text": "Option A", "cue": "Zero"}],
                }
            ],
        }
        pack.update(overrides)
        return pack

    # Valid zero point, exact end, and 250ms trailing tolerance pass.
    valid = validate_listening(base_pack(), pack_path)
    assert valid["duration_ms"] == 2000

    # Out-of-bounds evidence rejected with exact field path.
    bad_ev = base_pack()
    bad_ev["questions"][0]["evidence"] = [{"start_ms": 99000, "end_ms": 101000, "quote": "QA"}]
    with pytest.raises(ContentError) as exc:
        validate_listening(bad_ev, pack_path)
    assert exc.value.field == "questions[0].evidence[0].start_ms"

    # Out-of-bounds hints rejected with exact field path.
    bad_hint = base_pack()
    bad_hint["questions"][0]["hints"] = [
        {"start_ms": 99000, "end_ms": 101000, "choice": 0, "text": "QA", "cue": "QA"}
    ]
    with pytest.raises(ContentError) as exc:
        validate_listening(bad_hint, pack_path)
    assert exc.value.field == "questions[0].hints[0].start_ms"

    # Start at exact duration_ms (2000) is out of bounds.
    bad_start_edge = base_pack()
    bad_start_edge["questions"][0]["evidence"] = [{"start_ms": 2000, "end_ms": 2100, "quote": "edge"}]
    with pytest.raises(ContentError) as exc:
        validate_listening(bad_start_edge, pack_path)
    assert exc.value.field == "questions[0].evidence[0].start_ms"

    # End beyond duration_ms + 250ms tolerance is rejected.
    bad_end_tol = base_pack()
    bad_end_tol["questions"][0]["hints"] = [
        {"start_ms": 1500, "end_ms": 2251, "choice": 0, "text": "QA", "cue": "QA"}
    ]
    with pytest.raises(ContentError) as exc:
        validate_listening(bad_end_tol, pack_path)
    assert exc.value.field == "questions[0].hints[0].end_ms"

    # Inverted interval rejected with exact field path.
    inverted = base_pack()
    inverted["questions"][0]["evidence"] = [{"start_ms": 1200, "end_ms": 1200, "quote": "eq"}]
    with pytest.raises(ContentError) as exc:
        validate_listening(inverted, pack_path)
    assert exc.value.field == "questions[0].evidence[0]"

    # Legacy schema 2 with duration_ms=0 and schema 1 without duration remain importable.
    legacy_s2 = base_pack(duration_ms=0)
    legacy_s2["questions"][0]["evidence"] = [{"start_ms": 99000, "end_ms": 101000, "quote": "legacy"}]
    assert validate_listening(legacy_s2, pack_path)["duration_ms"] == 0

    legacy_s1 = {
        "schema": 1,
        "title": "Legacy Schema 1",
        "audio": "short-2s.wav",
        "transcript": "Full legacy transcript.",
        "questions": [
            {
                "id": "q1",
                "prompt": "Legacy Q?",
                "choices": ["A", "B"],
                "correct": 0,
                "evidence": [{"start_ms": 5000, "end_ms": 8000, "quote": "legacy"}],
            }
        ],
    }
    assert validate_listening(legacy_s1, pack_path)["duration_ms"] == 0


def test_writing_optional_starter_sentence_validation_and_roundtrip(db, tmp_path):
    base = {
        "id": "writing-starter-synth",
        "level": "CET6",
        "title": "Curiosity Habit",
        "prompt": "Continue the essay based on the given opening sentence.",
        "minutes": 30,
        "min_words": 120,
        "outline": ["Expand the opening idea."],
        "rubric": ["任务完成", "组织连贯", "语言准确"],
        "sample": "Curiosity is a lifelong habit. I keep learning.",
        "source": "Synthetic",
        "license": "original",
    }
    # 1) Backward compatibility: omitted starter_sentence works without error.
    no_starter_path = tmp_path / "no-starter.json"
    no_starter_path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    imported_old = import_material(db, tmp_path / "content", no_starter_path, "writing")
    assert imported_old.get("starter_sentence", "") == ""

    # 2) Valid starter_sentence is preserved through import and DB round-trip.
    with_starter = dict(base, id="writing-starter-ok", starter_sentence="  Curiosity is a lifelong habit.  ")
    starter_path = tmp_path / "with-starter.json"
    starter_path.write_text(json.dumps(with_starter, ensure_ascii=False), encoding="utf-8")
    imported = import_material(db, tmp_path / "content", starter_path, "writing")
    assert imported["starter_sentence"] == "Curiosity is a lifelong habit."
    restored = material_from_db(db, "writing-starter-ok")
    assert restored["starter_sentence"] == "Curiosity is a lifelong habit."

    # 3) Invalid starter_sentence (non-string or too long) raises ContentError with field='starter_sentence'.
    for bad_val in (123, ["Curiosity is a lifelong habit."], "x" * 601):
        bad = dict(base, starter_sentence=bad_val)
        with pytest.raises(ContentError) as exc:
            validate_writing(bad, starter_path)
        assert exc.value.field == "starter_sentence"
