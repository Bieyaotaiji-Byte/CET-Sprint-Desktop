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
