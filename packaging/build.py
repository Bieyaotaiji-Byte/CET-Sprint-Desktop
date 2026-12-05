"""Build and package CET Sprint for the current operating system.

Usage::

    python packaging/build.py            # build + smoke test + archive
    python packaging/build.py --skip-smoke

The script intentionally uses PyInstaller's one-directory mode: startup is
faster than one-file, and users can inspect/replace bundled demo content.
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
APP_NAME = "CET Sprint"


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
    subprocess.run([str(exe), "--smoke-test"], check=True, env=env, timeout=120)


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
        if sys.platform == "darwin":
            macos_sign(dist)
        if not args.skip_smoke:
            smoke(dist)
        target = archive(dist)
    print(f"\nBuilt: {target} ({target.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
