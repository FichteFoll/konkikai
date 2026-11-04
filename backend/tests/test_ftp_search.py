"""SFTP download bookkeeping and curl credential handling."""

from __future__ import annotations

import netrc
import subprocess

import pytest

from playerctl_web.media import ftp as ftp_search


def test_netrc_quote_round_trips_whitespace_quotes_and_backslashes(tmp_path):
    password = 'pa ss"wo\\rd'
    path = tmp_path / "netrc"
    path.write_text(
        f"machine host login {ftp_search._netrc_quote('user')} "
        f"password {ftp_search._netrc_quote(password)}\n"
    )
    path.chmod(0o600)
    assert netrc.netrc(str(path)).authenticators("host") == ("user", "", password)


class _FakeCurl:
    """Stands in for `subprocess.Popen`, writing `data` to curl's `-o` target."""

    def __init__(self, data: bytes, returncode: int):
        self.data = data
        self.returncode_after = returncode
        self.returncode = None

    def __call__(self, cmd, **_kwargs):
        out = cmd[cmd.index("-o") + 1]
        with open(out, "ab") as fh:
            fh.write(self.data)
        self.returncode = self.returncode_after
        return self

    def poll(self):
        return self.returncode

    def communicate(self):
        return "", "" if self.returncode == 0 else "curl: (18) transfer closed"


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    monkeypatch.setenv("FTP_DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(ftp_search, "_ftp_hostname", lambda: "host")
    monkeypatch.setattr(ftp_search, "_ftp_port", lambda: 22)
    monkeypatch.setattr(ftp_search, "_netrc_auth", lambda _host: ("user", "pw"))
    monkeypatch.setattr(ftp_search, "_rclone_vfs_refresh_download", lambda *_a: None)
    monkeypatch.setattr(ftp_search, "_pump_download_queue", lambda: None)
    monkeypatch.setattr(ftp_search, "_downloads", {})
    monkeypatch.setattr(ftp_search, "_download_queue", [])
    return tmp_path


def test_failed_download_keeps_marker_and_is_resumed_after_restart(downloads, monkeypatch):
    dest = downloads / "Show - 01.mkv"
    monkeypatch.setattr(subprocess, "Popen", _FakeCurl(b"partial", 18))
    with pytest.raises(RuntimeError, match="kept partial"):
        ftp_search._ftp_download("/dir/Show - 01.mkv", dest)
    assert ftp_search._incomplete_marker(dest).exists()

    # A restart loses the in-memory error status
    ftp_search._downloads.clear()
    result = ftp_search.start_download("/dir/Show - 01.mkv")
    assert result["status"] == "queued"
    assert ftp_search._download_queue == ["/dir/Show - 01.mkv"]


def test_finished_download_drops_marker_and_is_reported_done(downloads, monkeypatch):
    dest = downloads / "Show - 01.mkv"
    monkeypatch.setattr(subprocess, "Popen", _FakeCurl(b"complete", 0))
    ftp_search._ftp_download("/dir/Show - 01.mkv", dest)
    assert not ftp_search._incomplete_marker(dest).exists()

    result = ftp_search.start_download("/dir/Show - 01.mkv")
    assert result["status"] == "done"
    assert result["message"] == "Already downloaded"


@pytest.mark.parametrize(
    ("ftp_host", "env", "expected"),
    [
        ("host", {}, ("host", 22)),
        ("sftp://host:22", {}, ("host", 22)),
        ("https://host:8443/api", {}, ("host", 22)),
        ("https://host:8443", {"SFTP_PORT": "2200"}, ("host", 2200)),
        ("sftp://host:22", {"FTP_PORT": "2200"}, ("host", 2200)),
        ("user@[::1]:22", {}, ("::1", 22)),
        ("[::1]:443", {}, ("::1", 22)),
    ],
)
def test_sftp_endpoint_prefers_the_env_port_and_ignores_web_ports(monkeypatch, ftp_host, env, expected):
    monkeypatch.delenv("SFTP_PORT", raising=False)
    monkeypatch.delenv("FTP_PORT", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(ftp_search, "_ftp_host", lambda: ftp_host)

    assert ftp_search._parse_sftp_endpoint() == expected
