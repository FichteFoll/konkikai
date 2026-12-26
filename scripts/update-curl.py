#!/usr/bin/env python3
"""Pin the current curl for Windows in packaging/windows/curl.toml.

scripts/build-windows.py bundles the pinned build.
Its libraries are pinned as well, so that a new one, whose license needs a look,
shows up in the diff.
"""

from __future__ import annotations

import hashlib
import io
import re
import sys
import tomllib
import urllib.request
import zipfile
from pathlib import Path

LATEST_URL = "https://curl.se/windows/latest.cgi?p=win64-mingw.zip"
PIN = Path(__file__).resolve().parent.parent / "packaging" / "windows" / "curl.toml"


def latest_pin() -> dict:
    with urllib.request.urlopen(LATEST_URL, timeout=60) as response:
        url = response.geturl()
        data = response.read()
    match = re.fullmatch(r".*/curl-([0-9._]+)-win64-mingw\.zip", url)
    if not match:
        sys.exit(f"unexpected address of the latest curl: {url}")
    with urllib.request.urlopen(f"{url}.txt", timeout=60) as response:
        published = response.read().decode()
    sha256 = hashlib.sha256(data).hexdigest()
    if sha256 not in published.split():
        sys.exit(f"{url} does not match its published checksum")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        paths = [name.split("/") for name in archive.namelist()]
    libraries = sorted({path[2] for path in paths if path[1] == "dep" and len(path) > 3})
    return {"version": match[1], "sha256": sha256, "libraries": libraries}


def render(pin: dict) -> str:
    libraries = "".join(f'    "{library}",\n' for library in pin["libraries"])
    return (
        "# The curl in the Windows package, written by `mise run update:curl`.\n"
        f'version = "{pin["version"]}"\n'
        f'sha256 = "{pin["sha256"]}"\n'
        f"libraries = [\n{libraries}]\n"
    )


def main() -> int:
    old = tomllib.loads(PIN.read_text(encoding="utf-8"))
    new = latest_pin()
    if new == old:
        print(f"curl {old['version']} is current")
        return 0
    PIN.write_text(render(new), encoding="utf-8", newline="\n")
    print(f"Updated curl from {old['version']} to {new['version']}")
    for library in sorted(set(new["libraries"]) ^ set(old["libraries"])):
        print(f"  {'added' if library in new['libraries'] else 'removed'} library: {library}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
