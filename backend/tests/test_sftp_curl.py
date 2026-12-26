"""Finding a curl that can download over SFTP."""

from __future__ import annotations

import subprocess
import sys

import pytest

from konkikai.media.sftp import curl

WITHOUT_SFTP = "curl 8.13.0 (Windows) libcurl/8.13.0\nProtocols: dict file ftp ftps http https\n"
WITH_SFTP = "curl 8.24.0 libcurl/8.24.0 libssh2/1.11.1\nProtocols: ftp http https scp sftp\n"


@pytest.fixture
def install(tmp_path, monkeypatch):
    """Creates curl binaries that report the given `curl -V` output, and starts without any."""
    versions: dict[str, str] = {}
    name = "curl.exe" if sys.platform == "win32" else "curl"

    def create(directory: str, version: str) -> str:
        path = tmp_path / directory / name
        path.parent.mkdir(exist_ok=True)
        path.touch(mode=0o755)
        versions[str(path)] = version
        return str(path)

    def run(command, **_):
        return subprocess.CompletedProcess(command, 0, stdout=versions[command[0]], stderr="")

    monkeypatch.setattr(curl.winproc, "run", run)
    monkeypatch.setattr(curl.os, "get_exec_path", lambda: [str(tmp_path / d) for d in "ab"])
    curl.find_curl.cache_clear()
    yield create
    curl.find_curl.cache_clear()


def test_a_curl_without_sftp_is_skipped(install):
    install("a", WITHOUT_SFTP)
    expected = install("b", WITH_SFTP)

    assert curl.find_curl() == expected


def test_the_curl_next_to_the_frozen_executable_comes_first(install, tmp_path, monkeypatch):
    install("a", WITH_SFTP)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "app" / "konkikai.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "internal"), raising=False)
    monkeypatch.setattr(curl, "_NAME", "curl.exe")
    beside = tmp_path / "app" / "curl.exe"
    beside.parent.mkdir()
    beside.touch()
    monkeypatch.setattr(curl, "_supports_sftp", lambda path: path == str(beside))

    assert curl.find_curl() == str(beside)


def test_the_bundled_curl_comes_before_path(install, tmp_path, monkeypatch):
    install("a", WITH_SFTP)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "app" / "konkikai.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "internal"), raising=False)
    bundled = install("internal", WITH_SFTP)

    assert curl.find_curl() == bundled


def test_the_error_names_the_curl_that_lacks_sftp(install):
    unusable = install("a", WITHOUT_SFTP)

    with pytest.raises(curl.CurlNotFoundError) as error:
        curl.find_curl()

    assert unusable in str(error.value)
    assert "SFTP" in str(error.value)


def test_a_curl_installed_later_is_found(install):
    with pytest.raises(curl.CurlNotFoundError):
        curl.find_curl()

    expected = install("b", WITH_SFTP)

    assert curl.find_curl() == expected
