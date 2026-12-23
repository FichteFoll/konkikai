"""Search routing, and search script resolution and invocation."""

from __future__ import annotations

from konkikai.media.sftp import listing as sftp_listing
from konkikai.media.sftp import search as sftp_search
from konkikai.media.sftp import settings as sftp_settings


def test_search_script_takes_precedence_over_the_index(monkeypatch):
    listed: list[str] = []
    hit = {"name": "Show - 01.mkv", "path": "/Show/Show - 01.mkv", "source": "script"}
    monkeypatch.setattr(sftp_settings, "search_script", lambda: "x")
    monkeypatch.setattr(sftp_settings, "configured_host", lambda: "host")
    monkeypatch.setattr(sftp_search, "search_via_script", lambda q: [hit])
    monkeypatch.setattr(sftp_listing, "list_dir", lambda path, **_: listed.append(path))

    result = sftp_search.unified_search("show 01")

    assert result == {"ok": True, "results": [hit], "count": 1, "source": "script"}
    assert listed == []


def test_search_without_script_or_host_is_not_configured(monkeypatch):
    monkeypatch.setattr(sftp_settings, "search_script", lambda: "")
    monkeypatch.setattr(sftp_settings, "configured_host", lambda: "")

    result = sftp_search.unified_search("show 01")

    assert result["ok"] is False
    assert result["error"] == "not_configured"
    assert "downloads.ftp_host" in result["message"]
    assert result["results"] == []


def test_resolve_search_script_prefers_frozen_exe_dir_over_cwd(tmp_path, monkeypatch):
    exe_dir = tmp_path / "app"
    cwd = tmp_path / "cwd"
    exe_dir.mkdir()
    cwd.mkdir()
    (exe_dir / "pcs_search.py").write_text("exe\n", encoding="utf-8")
    (cwd / "pcs_search.py").write_text("cwd\n", encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(
        sftp_search.sys if hasattr(sftp_search, "sys") else __import__("sys"),
        "frozen",
        True,
        raising=False,
    )
    import sys

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "konkikai.exe"), raising=False)
    assert sftp_search._resolve_search_script("pcs_search.py") == str(
        (exe_dir / "pcs_search.py").resolve()
    )


def test_resolve_search_script_ignores_cwd_when_not_frozen(tmp_path, monkeypatch):
    script = tmp_path / "pcs_search.py"
    script.write_text("print('ok')\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    import sys

    monkeypatch.setattr(sys, "frozen", False, raising=False)
    # Not absolute, not on PATH → None (cwd must not win)
    assert sftp_search._resolve_search_script("pcs_search.py") is None


def test_search_script_argv_uses_sys_executable_when_unfrozen(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "pcs_search.py"
    script.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    argv = sftp_search._search_script_argv(str(script))
    assert argv == [sys.executable, str(script)]


def test_search_script_argv_frozen_uses_path_python(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "pcs_search.py"
    script.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "konkikai.exe"))
    monkeypatch.setattr(
        sftp_search, "_python_for_search_script", lambda: str(tmp_path / "python.exe")
    )
    argv = sftp_search._search_script_argv(str(script))
    assert argv == [str(tmp_path / "python.exe"), str(script)]


def test_search_script_argv_frozen_without_python_returns_none(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "pcs_search.py"
    script.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sftp_search, "_python_for_search_script", lambda: None)
    assert sftp_search._search_script_argv(str(script)) is None


def test_search_script_argv_posix_executable_py_keeps_shebang(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "pcs_search.py"
    script.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert sftp_search._search_script_argv(str(script)) == [str(script)]


def test_search_script_refuses_bat_on_windows(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "search.bat"
    script.write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setattr(sys, "platform", "win32")
    assert sftp_search._search_script_argv(str(script)) is None


def test_search_via_script_runs_a_python_helper(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "pcs_search.py"
    script.write_text(
        "import sys\nprint('/media/library/' + sys.argv[1] + '.mkv')\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("KONKIKAI_SEARCH_SCRIPT", str(script))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    rows = sftp_search.search_via_script("Show")
    assert rows == [
        {
            "name": "Show.mkv",
            "path": "/media/library/Show.mkv",
            "source": "script",
        }
    ]
