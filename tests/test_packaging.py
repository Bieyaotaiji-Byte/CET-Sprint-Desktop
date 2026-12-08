"""Tests for Linux packaging ELF GLIBC baseline verification."""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_SPEC = importlib.util.spec_from_file_location("cet_packaging_build", ROOT / "packaging" / "build.py")
assert _SPEC and _SPEC.loader
build_mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build_mod)


def test_parse_imported_glibc_symbols_distinguishes_und_from_defined():
    sample = """
Symbol table '.dynsym' contains 7 entries:
   Num:    Value          Size Type    Bind   Vis      Ndx Name
     0: 0000000000000000     0 NOTYPE  LOCAL  DEFAULT  UND
     1: 0000000000000000     0 FUNC    GLOBAL DEFAULT  UND pthread_join@GLIBC_2.34 (4)
     2: 0000000000000000     0 FUNC    GLOBAL DEFAULT  UND statx@GLIBC_2.28 (5)
     3: 0000000000001234    32 FUNC    GLOBAL DEFAULT   14 exported_default@@GLIBC_2.43
     4: 0000000000001280    16 FUNC    GLOBAL DEFAULT   14 exported_compat@GLIBC_2.43
     5: 0000000000000000     0 OBJECT  GLOBAL DEFAULT  ABS GLIBC_2.43
     6: 0000000000000000     0 FUNC    GLOBAL DEFAULT  UND g_new_api@GLIBC_2.43 (9)
"""
    imports = build_mod.parse_imported_glibc_symbols(sample)
    assert imports == [
        ("pthread_join", "GLIBC_2.34"),
        ("statx", "GLIBC_2.28"),
        ("g_new_api", "GLIBC_2.43"),
    ]


def test_check_linux_glibc_passes_at_limit_and_fails_with_clear_signal(tmp_path, monkeypatch):
    bundle = tmp_path / "CET Sprint"
    internal = bundle / "_internal"
    internal.mkdir(parents=True)
    elf_ok = internal / "libok.so.0"
    elf_bad = internal / "libglib-2.0.so.0"
    non_elf = internal / "readme.txt"
    elf_ok.write_bytes(b"\x7fELF\x02\x01\x01\x00")
    elf_bad.write_bytes(b"\x7fELF\x02\x01\x01\x00")
    non_elf.write_text("GLIBC_2.99 in plain text must be ignored", encoding="utf-8")

    outputs = {
        str(elf_ok): (
            "     1: 0000000000000000     0 FUNC    GLOBAL DEFAULT  UND foo@GLIBC_2.39 (2)\n"
            "     2: 0000000000000000     0 FUNC    GLOBAL DEFAULT   14 bar@@GLIBC_2.43\n"
        ),
        str(elf_bad): (
            "     1: 0000000000000000     0 FUNC    GLOBAL DEFAULT  UND dup3@GLIBC_2.9 (2)\n"
            "     2: 0000000000000000     0 FUNC    GLOBAL DEFAULT  UND future_call@GLIBC_2.43 (3)\n"
        ),
    }

    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout=outputs[cmd[-1]], stderr="")

    monkeypatch.setattr(build_mod.shutil, "which", lambda name: "/usr/bin/readelf")
    monkeypatch.setattr(build_mod.subprocess, "run", fake_run)

    with pytest.raises(SystemExit) as exc:
        build_mod.check_linux_glibc(bundle, max_glibc="2.39")
    msg = str(exc.value)
    assert "GLIBC_2.39" in msg
    assert "_internal/libglib-2.0.so.0" in msg
    assert "GLIBC_2.43" in msg
    assert "future_call" in msg
    assert "libok.so.0" not in msg

    # Removing the offending ELF should pass cleanly with max imported GLIBC_2.39.
    elf_bad.unlink()
    count, max_tag = build_mod.check_linux_glibc(bundle, max_glibc="2.39")
    assert count == 1
    assert max_tag == "GLIBC_2.39"


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("readelf"), reason="Linux readelf required")
def test_check_linux_glibc_real_readelf_on_system_binary(tmp_path):
    bundle = tmp_path / "CET Sprint"
    bundle.mkdir()
    real_elf = Path(sys.executable).resolve()
    copied = bundle / "python-bin"
    shutil.copy2(real_elf, copied)

    count, max_tag = build_mod.check_linux_glibc(bundle, max_glibc="2.99")
    assert count == 1
    assert max_tag is not None and max_tag.startswith("GLIBC_")

    with pytest.raises(SystemExit) as exc:
        build_mod.check_linux_glibc(bundle, max_glibc="2.0")
    assert "python-bin" in str(exc.value)
    assert "GLIBC_2.0" in str(exc.value)



def test_pyinstaller_spec_bundles_only_fsrs_and_typing_extensions_licenses():
    spec_path = ROOT / "packaging" / "cet_sprint.spec"
    source = spec_path.read_text(encoding="utf-8")
    ns: dict[str, object] = {"SPECPATH": str(spec_path.parent)}
    # Extract and execute only up to the Analysis(...) call so we can test the helper cleanly.
    helper_src = source.split("\na = Analysis(", 1)[0]
    exec(compile(helper_src, str(spec_path), "exec"), ns)
    datas = ns["_dependency_license_datas"]()
    dests = {dest for _, dest in datas}
    assert dests == {"licenses/fsrs", "licenses/typing_extensions"}
    by_dest: dict[str, list[Path]] = {}
    for src, dest in datas:
        fp = Path(src)
        assert fp.is_file()
        by_dest.setdefault(dest, []).append(fp)
    fsrs_text = "\n".join(fp.read_text(encoding="utf-8") for fp in by_dest["licenses/fsrs"])
    te_text = "\n".join(fp.read_text(encoding="utf-8") for fp in by_dest["licenses/typing_extensions"])
    assert "MIT License" in fsrs_text and "Open Spaced Repetition" in fsrs_text
    assert "PYTHON SOFTWARE FOUNDATION LICENSE VERSION 2" in te_text
