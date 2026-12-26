"""The curl download of the Windows package build."""

from __future__ import annotations

import hashlib
import importlib.util
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build-windows.py"
spec = importlib.util.spec_from_file_location("build_windows", SCRIPT)
build_windows = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_windows)


@pytest.fixture
def archive(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "curl.zip"
    with zipfile.ZipFile(path, "w") as z:
        for name in (
            "bin/curl.exe",
            "bin/trurl.exe",
            "COPYING.txt",
            "BUILD-MANIFEST.txt",
            "dep/libssh2/COPYING.txt",
            "dep/libssh2/NEWS.txt",
            "dep/zlibng/LICENSE.md",
            "docs/COPYING.txt",
        ):
            z.writestr(f"curl-1.0/{name}", name)
    monkeypatch.setattr(build_windows, "CURL_URL", path.as_uri())
    monkeypatch.setattr(build_windows, "CURL_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    return path


def test_curl_is_extracted_with_the_licenses_of_its_libraries(archive, tmp_path):
    target = tmp_path / "out"

    build_windows.fetch_curl(target)

    files = {p.relative_to(target).as_posix(): p.read_text() for p in target.rglob("*.*")}
    assert files == {
        "curl.exe": "bin/curl.exe",
        "licenses/curl.txt": "COPYING.txt",
        "licenses/libssh2.txt": "dep/libssh2/COPYING.txt",
        "licenses/zlibng.txt": "dep/zlibng/LICENSE.md",
        "licenses/BUILD-MANIFEST.txt": "BUILD-MANIFEST.txt",
    }


def test_a_changed_curl_archive_stops_the_build(archive, tmp_path, monkeypatch):
    monkeypatch.setattr(build_windows, "CURL_SHA256", "0" * 64)

    with pytest.raises(SystemExit, match="checksum"):
        build_windows.fetch_curl(tmp_path / "out")

    assert not (tmp_path / "out").exists()
