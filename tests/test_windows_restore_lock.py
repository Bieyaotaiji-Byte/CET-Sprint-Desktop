"""Windows native file-handle lock regression for backup restore."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import wave

import pytest

from cet_sprint.content import import_material, material_from_db
from cet_sprint.db import Database


def _write_test_wav(path: Path, seconds: int, amplitude: int = 0) -> None:
    sample_rate = 8000
    frame_count = sample_rate * seconds
    sample = struct.pack("<h", amplitude)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(sample * frame_count)


def _make_listening_pack(
    folder: Path,
    material_id: str,
    title: str,
    audio_name: str,
    seconds: int,
    amplitude: int = 0,
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    _write_test_wav(folder / audio_name, seconds, amplitude=amplitude)
    pack = {
        "schema": 2,
        "id": material_id,
        "kind": "imported",
        "level": "CET6",
        "title": title,
        "audio": audio_name,
        "duration_ms": seconds * 1000,
        "segments": [{"start_ms": 0, "end_ms": seconds * 1000, "text": f"Transcript for {material_id}."}],
        "questions": [
            {
                "id": "q1",
                "prompt": f"Question for {material_id}?",
                "choices": ["Option A", "Option B"],
                "correct": 0,
                "explanation": "Because it matches.",
            }
        ],
    }
    json_path = folder / f"{material_id}.json"
    json_path.write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
    return json_path


@contextmanager
def _hold_windows_file_without_delete_share(path: Path):
    """Hold a real Windows file handle with read sharing only (no FILE_SHARE_DELETE)."""
    import ctypes
    from ctypes import wintypes

    GENERIC_READ = 0x80000000
    FILE_SHARE_READ = 0x00000001
    OPEN_EXISTING = 3
    FILE_ATTRIBUTE_NORMAL = 0x00000080
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.CreateFileW(
        str(path),
        GENERIC_READ,
        FILE_SHARE_READ,
        None,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if handle in (None, INVALID_HANDLE_VALUE):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield handle
    finally:
        kernel32.CloseHandle(handle)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native file-lock semantics required")
def test_restore_windows_real_handle_lock_preserves_old_data_and_recovers_after_release(tmp_path):
    # 1. Isolated canary: prove a real Windows handle without FILE_SHARE_DELETE blocks os.replace.
    canary_dir = tmp_path / "win_lock_canary"
    canary_dir.mkdir(parents=True, exist_ok=True)
    canary_src = canary_dir / "new.bin"
    canary_dst = canary_dir / "target.bin"
    canary_src.write_bytes(b"new-canary-bytes")
    canary_dst.write_bytes(b"old-canary-bytes")

    with _hold_windows_file_without_delete_share(canary_dst):
        assert canary_dst.read_bytes() == b"old-canary-bytes"
        with pytest.raises(OSError) as canary_exc:
            os.replace(canary_src, canary_dst)
        assert canary_exc.value.winerror in {5, 32}
        assert canary_dst.read_bytes() == b"old-canary-bytes"
        assert canary_src.is_file()

    os.replace(canary_src, canary_dst)
    assert canary_dst.read_bytes() == b"new-canary-bytes"

    # 2. Real restore under native Windows file lock on target study.sqlite3 (no os.replace mock).
    dir_a = tmp_path / "win_dir_a"
    dir_b = tmp_path / "win_dir_b"
    src_root = tmp_path / "win_lock_src"

    pack_a = _make_listening_pack(src_root / "a", "mat-win-lock", "Pack A", "shared.wav", seconds=2, amplitude=130)
    pack_b = _make_listening_pack(src_root / "b", "mat-win-lock", "Pack B", "shared.wav", seconds=4, amplitude=880)
    sha_a = hashlib.sha256((src_root / "a" / "shared.wav").read_bytes()).hexdigest()
    sha_b = hashlib.sha256((src_root / "b" / "shared.wav").read_bytes()).hexdigest()
    assert sha_a != sha_b

    db_a = Database(dir_a / "study.sqlite3")
    try:
        import_material(db_a, dir_a / "content", pack_a, "listening")
        db_a.set_setting("daily_minutes", "30")
        backup_a = tmp_path / "win_backup_a.zip"
        db_a.backup(backup_a)
    finally:
        db_a.close()

    db_b = Database(dir_b / "study.sqlite3")
    try:
        import_material(db_b, dir_b / "content", pack_b, "listening")
        db_b.set_setting("daily_minutes", "75")
        draft_b = db_b.create_attempt("mat-win-lock", "listening", "assisted", "CET6", 1)
        db_b.save_draft(draft_b, {"answers": {"0": 0}, "position_ms": 2500, "text": "", "current_index": 0})
    finally:
        db_b.close()

    b_db_path = dir_b / "study.sqlite3"
    b_audio_path = dir_b / "content" / "mat-win-lock" / "shared.wav"
    b_db_sha_before = hashlib.sha256(b_db_path.read_bytes()).hexdigest()
    backup_a_sha_before = hashlib.sha256(backup_a.read_bytes()).hexdigest()
    assert hashlib.sha256(b_audio_path.read_bytes()).hexdigest() == sha_b

    with _hold_windows_file_without_delete_share(b_db_path):
        assert hashlib.sha256(b_db_path.read_bytes()).hexdigest() == b_db_sha_before
        with pytest.raises(OSError) as restore_exc:
            Database.restore_backup(backup_a, dir_b)
        assert restore_exc.value.winerror in {5, 32}

        # While still locked after failed restore: old DB, old audio, backup ZIP intact; staging cleaned.
        assert hashlib.sha256(b_db_path.read_bytes()).hexdigest() == b_db_sha_before
        assert hashlib.sha256(b_audio_path.read_bytes()).hexdigest() == sha_b
        assert hashlib.sha256(backup_a.read_bytes()).hexdigest() == backup_a_sha_before
        assert list((dir_b / "content").glob("restored-*")) == []
        assert list(dir_b.glob(".study.sqlite3.*.tmp")) == []

    # Verify old DB opens cleanly with original settings, audio path, and draft preserved.
    db_b_after = Database(b_db_path)
    try:
        assert db_b_after.get_setting("daily_minutes") == "75"
        assert Path(db_b_after.get_material("mat-win-lock")["audio_path"]) == b_audio_path
        draft = db_b_after.unfinished_attempt("mat-win-lock")
        assert draft is not None and json.loads(draft["draft_json"])["position_ms"] == 2500
    finally:
        db_b_after.close()

    # 3. After releasing the handle, restoring the same ZIP succeeds with new DB and new audio.
    warnings: list[str] = []
    restored_db = Database.restore_backup(backup_a, dir_b, warnings=warnings)
    assert warnings == []
    assert hashlib.sha256(backup_a.read_bytes()).hexdigest() == backup_a_sha_before
    assert list(dir_b.glob(".study.sqlite3.*.tmp")) == []

    db_restored = Database(restored_db)
    try:
        assert db_restored.get_setting("daily_minutes") == "30"
        assert db_restored.unfinished_attempt("mat-win-lock") is None
        new_audio = Path(db_restored.get_material("mat-win-lock")["audio_path"])
        assert new_audio.is_relative_to(dir_b / "content") and new_audio.is_file()
        assert hashlib.sha256(new_audio.read_bytes()).hexdigest() == sha_a
        assert Path(material_from_db(db_restored, "mat-win-lock")["audio_path"]) == new_audio
    finally:
        db_restored.close()
