#!/usr/bin/env python3
"""Build the Windows onedir package (run on Windows).

Steps:
  1. npm ci && npm run build in frontend/ (unless --skip-frontend finds a build)
  2. download curl with its licenses to build/curl (Windows only)
  3. pyinstaller packaging/windows/konkikai.spec, run by uv
     with the dependencies locked in backend/uv.lock

Artifacts land in dist/konkikai/. Place mpv.exe next to konkikai.exe
(or on PATH) before running.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

_CURL = tomllib.loads((ROOT / "packaging" / "windows" / "curl.toml").read_text(encoding="utf-8"))
CURL_SHA256 = _CURL["sha256"]
CURL_URL = "https://curl.se/windows/dl-{0}/curl-{0}-win64-mingw.zip".format(_CURL["version"])
_CURL_LICENSE = re.compile(r"(?:dep/(?P<library>[^/]+)/)?(?:COPYING|LICENSE)\.(?:txt|md)")


def run(cmd: list[str], *, cwd: Path | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.check_call(cmd, cwd=cwd or ROOT)


def fetch_curl(target: Path) -> None:
    """Put `curl.exe` and the licenses of everything built into it below `target`."""
    print(f"+ download {CURL_URL}", flush=True)
    try:
        with urllib.request.urlopen(CURL_URL, timeout=60) as response:
            data = response.read()
    except urllib.error.URLError as e:
        sys.exit(f"cannot download curl: {e}; run `mise run update:curl` if that build is gone")
    if hashlib.sha256(data).hexdigest() != CURL_SHA256:
        sys.exit(f"checksum mismatch for {CURL_URL}")

    licenses = target / "licenses"
    licenses.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            path = name.partition("/")[2]
            if path == "bin/curl.exe":
                (target / "curl.exe").write_bytes(archive.read(name))
            elif path == "BUILD-MANIFEST.txt":
                (licenses / path).write_bytes(archive.read(name))
            elif match := _CURL_LICENSE.fullmatch(path):
                library = match["library"] or "curl"
                (licenses / f"{library}.txt").write_bytes(archive.read(name))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-frontend",
        action="store_true",
        help="Reuse an existing frontend/dist-spa build",
    )
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        print(
            "Warning: this script is intended for Windows; "
            f"running on {sys.platform} is only useful for frontend checks.",
            flush=True,
        )

    uv = shutil.which("uv")
    if not uv:
        sys.exit("uv not found, install it from https://docs.astral.sh/uv/")

    spa = ROOT / "frontend" / "dist-spa" / "index.html"
    if not args.skip_frontend or not spa.is_file():
        npm = shutil.which("npm")
        if not npm:
            sys.exit("npm not found — install Node.js or pass --skip-frontend with a built SPA")
        run([npm, "ci"], cwd=ROOT / "frontend")
        run([npm, "run", "build"], cwd=ROOT / "frontend")
    if not spa.is_file():
        sys.exit(f"SPA missing at {spa}")

    # Clean previous build outputs so COLLECT does not merge stale files.
    for path in (ROOT / "build", ROOT / "dist" / "konkikai"):
        if path.exists():
            shutil.rmtree(path)

    if sys.platform == "win32":
        fetch_curl(ROOT / "build" / "curl")

    run(
        [
            uv,
            "run",
            "--project",
            str(ROOT / "backend"),
            "--locked",
            "--group",
            "package",
            "pyinstaller",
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
