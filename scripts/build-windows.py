#!/usr/bin/env python3
"""Build the Windows onedir package (run on Windows).

Steps:
  1. npm ci && npm run build in frontend/ (unless --skip-frontend finds a build)
  2. pip install -e backend + pyinstaller
  3. pyinstaller packaging/windows/konkikai.spec

Artifacts land in dist/konkikai/. Place mpv.exe next to konkikai.exe
(or on PATH) before running.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(cmd: list[str], *, cwd: Path | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.check_call(cmd, cwd=cwd or ROOT)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-frontend",
        action="store_true",
        help="Reuse an existing frontend/dist-spa build",
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python used for pip / PyInstaller (default: this interpreter)",
    )
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print(
            "Warning: this script is intended for Windows; "
            f"running on {sys.platform} is only useful for frontend checks.",
            flush=True,
        )

    spa = ROOT / "frontend" / "dist-spa" / "index.html"
    if not args.skip_frontend or not spa.is_file():
        npm = shutil.which("npm")
        if not npm:
            sys.exit("npm not found — install Node.js or pass --skip-frontend with a built SPA")
        run([npm, "ci"], cwd=ROOT / "frontend")
        run([npm, "run", "build"], cwd=ROOT / "frontend")
    if not spa.is_file():
        sys.exit(f"SPA missing at {spa}")

    py = args.python
    run([py, "-m", "pip", "install", "-e", str(ROOT / "backend"), "pyinstaller"])

    # Clean previous build outputs so COLLECT does not merge stale files.
    for path in (ROOT / "build", ROOT / "dist" / "konkikai"):
        if path.exists():
            shutil.rmtree(path)

    run(
        [
            py,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            str(ROOT / "packaging" / "windows" / "konkikai.spec"),
        ]
    )

    out = ROOT / "dist" / "konkikai"
    exe = out / "konkikai.exe"
    if not exe.is_file() and not (out / "konkikai").is_file():
        # Non-Windows builds name the binary without .exe
        candidates = list(out.glob("konkikai*"))
        if not candidates:
            sys.exit(f"PyInstaller finished but {out} has no konkikai binary")
    print(f"Built {out}", flush=True)
    print("Put mpv.exe next to the binary (or on PATH), then run konkikai.exe.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
