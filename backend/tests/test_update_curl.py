"""Pinning the current curl for the Windows package."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import tomllib
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "update-curl.py"
spec = importlib.util.spec_from_file_location("update_curl", SCRIPT)
update_curl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update_curl)

URL = "https://curl.se/windows/dl-9.0.0_1/curl-9.0.0_1-win64-mingw.zip"
OLD = {"version": "8.0.0_1", "sha256": "0" * 64, "libraries": ["libssh2", "zlib"]}


class _Response(io.BytesIO):
    def geturl(self):
        return URL


@pytest.fixture
def site(tmp_path, monkeypatch):
    """The latest curl 9.0.0_1 on curl.se, and a pin of an older one."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in ("bin/curl.exe", "dep/", "dep/libssh2/COPYING.txt", "dep/zstd/LICENSE.txt"):
            archive.writestr(f"curl-9.0.0_1-win64-mingw/{name}", "")
    data = buffer.getvalue()
    pages = {
        update_curl.LATEST_URL: data,
        f"{URL}.txt": f"SHA256 (x.zip) = {hashlib.sha256(data).hexdigest()}\n".encode(),
    }
    monkeypatch.setattr(
        update_curl.urllib.request,
        "urlopen",
        lambda url, timeout: contextlib.closing(_Response(pages[url])),
    )
    pin = tmp_path / "curl.toml"
    pin.write_text(update_curl.render(OLD), encoding="utf-8")
    monkeypatch.setattr(update_curl, "PIN", pin)
    return pages


def test_the_pin_moves_to_the_latest_build(site, capsys):
    update_curl.main()

    assert tomllib.loads(update_curl.PIN.read_text(encoding="utf-8")) == {
        "version": "9.0.0_1",
        "sha256": hashlib.sha256(site[update_curl.LATEST_URL]).hexdigest(),
        "libraries": ["libssh2", "zstd"],
    }
    output = capsys.readouterr().out
    assert "added library: zstd" in output
    assert "removed library: zlib" in output

    update_curl.main()
    assert "9.0.0_1 is current" in capsys.readouterr().out


def test_a_checksum_mismatch_keeps_the_pin(site):
    site[f"{URL}.txt"] = b"SHA256 (x.zip) = 1234\n"

    with pytest.raises(SystemExit, match="checksum"):
        update_curl.main()

    assert tomllib.loads(update_curl.PIN.read_text(encoding="utf-8")) == OLD
