"""Build and package CET Sprint for the current operating system.

Usage::

    python packaging/build.py            # build + verify + smoke test + archive
    python packaging/build.py --skip-smoke

The script intentionally uses PyInstaller's one-directory mode: startup is
faster than one-file, and users can inspect/replace bundled demo content.
"""
from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
APP_NAME = "CET Sprint"
DEFAULT_MAX_GLIBC = "2.39"
ELF_MAGIC = b"\x7fELF"
_GLIBC_IMPORT_RE = re.compile(r"^([^@]+)@(GLIBC_(?:PRIVATE|\d+(?:\.\d+)*))$")


def run(command: list[str], **kwargs) -> None:
    print("+", " ".join(command))
    subprocess.run(command, check=True, **kwargs)


def clean() -> None:
    if DIST.exists():
        shutil.rmtree(DIST)


def pyinstaller(dist: Path, work: Path) -> None:
    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(dist),
            "--workpath",
            str(work),
            str(ROOT / "packaging" / "cet_sprint.spec"),
        ],
        cwd=ROOT,
    )


def executable_path(dist: Path) -> Path:
    if sys.platform == "darwin":
        return dist / f"{APP_NAME}.app" / "Contents" / "MacOS" / APP_NAME
    if sys.platform == "win32":
        return dist / APP_NAME / f"{APP_NAME}.exe"
    return dist / APP_NAME / APP_NAME


def _parse_glibc_version(text: str) -> tuple[int, ...]:
    parts = text.strip().split(".")
    if not parts or any(not part.isdigit() for part in parts):
        raise ValueError(f"invalid GLIBC version: {text!r}")
    return tuple(int(part) for part in parts)


def _glibc_exceeds(version: tuple[int, ...], limit: tuple[int, ...]) -> bool:
    width = max(len(version), len(limit))
    v = version + (0,) * (width - len(version))
    lim = limit + (0,) * (width - len(limit))
    return v > lim


def _is_elf_file(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    try:
        with path.open("rb") as fh:
            return fh.read(4) == ELF_MAGIC
    except OSError:
        return False


def parse_imported_glibc_symbols(readelf_output: str) -> list[tuple[str, str]]:
    """Return (symbol, GLIBC_*) pairs strictly from UND (imported) dynsyms."""
    imports: list[tuple[str, str]] = []
    for raw_line in readelf_output.splitlines():
        parts = raw_line.split()
        if len(parts) < 8 or not parts[0].endswith(":"):
            continue
        if parts[6] != "UND":
            continue
        sym_token = parts[7]
        if "@@" in sym_token:
            continue
        match = _GLIBC_IMPORT_RE.match(sym_token)
        if match:
            imports.append((match.group(1), match.group(2)))
    return imports


def check_linux_glibc(
    bundle_dir: Path,
    max_glibc: str = DEFAULT_MAX_GLIBC,
) -> tuple[int, str | None]:
    """Verify every bundled Linux ELF only imports GLIBC <= max_glibc."""
    readelf = shutil.which("readelf")
    if not readelf:
        raise SystemExit(
            "Linux ELF GLIBC check failed: 'readelf' not found in PATH (install binutils)."
        )
    limit = _parse_glibc_version(max_glibc)
    elf_files = [p for p in sorted(bundle_dir.rglob("*")) if _is_elf_file(p)]
    if not elf_files:
        raise SystemExit(f"Linux ELF GLIBC check failed: no ELF binaries found under {bundle_dir}")

    env = dict(os.environ)
    env["LC_ALL"] = "C"
    max_seen: tuple[int, ...] | None = None
    max_seen_tag: str | None = None
    violations: list[str] = []

    for elf in elf_files:
        proc = subprocess.run(
            [readelf, "-W", "--dyn-syms", str(elf)],
            check=True,
            capture_output=True,
            text=True,
            env=env,
        )
        rel = elf.relative_to(bundle_dir).as_posix()
        offending: dict[str, list[str]] = {}
        for symbol, tag in parse_imported_glibc_symbols(proc.stdout):
            if tag == "GLIBC_PRIVATE":
                offending.setdefault(tag, []).append(symbol)
                continue
            ver = _parse_glibc_version(tag.removeprefix("GLIBC_"))
            if max_seen is None or _glibc_exceeds(ver, max_seen):
                max_seen = ver
                max_seen_tag = tag
            if _glibc_exceeds(ver, limit):
                offending.setdefault(tag, []).append(symbol)
        if offending:
            detail = ", ".join(
                f"{tag} ({', '.join(sorted(set(syms))[:5])})"
                for tag, syms in sorted(offending.items())
            )
            violations.append(f"  - {rel}: {detail}")

    if violations:
        raise SystemExit(
            f"Linux ELF GLIBC check FAILED (limit GLIBC_{max_glibc}, "
            f"inspected {len(elf_files)} ELF files):\n" + "\n".join(violations)
        )
    print(
        f"Linux ELF GLIBC check PASS: {len(elf_files)} ELF files inspected, "
        f"max imported {max_seen_tag or 'none'} <= GLIBC_{max_glibc}"
    )
    return len(elf_files), max_seen_tag


def macos_sign(dist: Path) -> None:
    app = dist / f"{APP_NAME}.app"
    if not app.exists():
        return
    # PyInstaller's BUNDLE step can fail when extended attributes from the
    # workspace survive into the bundle. Strip them before re-signing.
    if shutil.which("xattr"):
        subprocess.run(["xattr", "-cr", str(app)], check=False)
    if shutil.which("codesign"):
        subprocess.run(
            ["codesign", "--force", "--deep", "--sign", "-", str(app)],
            check=False,
        )
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=False)


def smoke(dist: Path) -> None:
    exe = executable_path(dist)
    if not exe.exists():
        raise SystemExit(f"missing built executable: {exe}")
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["CET_SPRINT_DATA_DIR"] = str(dist.parent / "smoke-data")
    subprocess.run([str(exe), "--smoke-test"], check=True, env=env, cwd=dist.parent, timeout=120)


def archive(dist: Path) -> Path:
    system = {"darwin": "macOS", "win32": "Windows"}.get(sys.platform, "Linux")
    machine = platform.machine().lower()
    machine = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(
        machine, machine
    )
    DIST.mkdir(parents=True, exist_ok=True)
    base = DIST / f"CET-Sprint-{system}-{machine}"
    if sys.platform == "darwin":
        app = dist / f"{APP_NAME}.app"
        target = base.with_suffix(".zip")
        run(
            [
                "ditto",
                "-c",
                "-k",
                "--norsrc",
                "--keepParent",
                str(app),
                str(target),
            ]
        )
        return target
    if sys.platform == "win32":
        target = base.with_suffix(".zip")
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in (dist / APP_NAME).rglob("*"):
                if path.is_file():
                    zf.write(path, path.relative_to(dist))
        return target
    target = base.with_suffix(".tar.gz")
    run(["tar", "-czf", str(target), "-C", str(dist), APP_NAME])
    return target


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-smoke", action="store_true")
    parser.add_argument("--no-clean", action="store_true")
    parser.add_argument("--max-glibc", default=DEFAULT_MAX_GLIBC)
    args = parser.parse_args()
    if not args.no_clean:
        clean()
    # Build outside the project directory. Cloud-synced folders (OneDrive,
    # iCloud) attach FinderInfo/file-provider xattrs that make codesign fail.
    with tempfile.TemporaryDirectory(prefix="cet-sprint-build-") as tmp:
        root = Path(tmp)
        dist = root / "dist"
        work = root / "work"
        pyinstaller(dist, work)
        if sys.platform.startswith("linux"):
            check_linux_glibc(dist / APP_NAME, max_glibc=args.max_glibc)
        if sys.platform == "darwin":
            macos_sign(dist)
        if not args.skip_smoke:
            smoke(dist)
        target = archive(dist)
    print(f"\nBuilt: {target} ({target.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
