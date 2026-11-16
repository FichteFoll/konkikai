from pathlib import Path

import pytest

from konkikai import backend, paths
from konkikai.anilist import catalog, overrides, relations, sessions
from konkikai.web import dual_server, notifications

# Unix XDG mappings used when not on Windows.
XDG_HOMES = [
    (paths.config_dir, "XDG_CONFIG_HOME", (".config",)),
    (paths.cache_dir, "XDG_CACHE_HOME", (".cache",)),
    (paths.data_dir, "XDG_DATA_HOME", (".local", "share")),
    (paths.state_dir, "XDG_STATE_HOME", (".local", "state")),
]

# Windows env vars that override the AppData bases.
WIN_HOMES = [
    (paths.config_dir, "APPDATA", ("AppData", "Roaming")),
    (paths.cache_dir, "LOCALAPPDATA", ("AppData", "Local")),
    (paths.data_dir, "LOCALAPPDATA", ("AppData", "Local")),
    (paths.state_dir, "LOCALAPPDATA", ("AppData", "Local")),
]


@pytest.mark.parametrize(("func", "var", "default"), XDG_HOMES)
def test_xdg_variable_is_used_when_set(func, var, default, tmp_path, monkeypatch):
    if paths._IS_WINDOWS:
        pytest.skip("XDG paths are not used on Windows")
    monkeypatch.setenv(var, str(tmp_path / "x"))
    assert func() == tmp_path / "x" / "konkikai"


@pytest.mark.parametrize("value", [None, "  "])
@pytest.mark.parametrize(("func", "var", "default"), XDG_HOMES)
def test_xdg_default_when_unset_or_empty(func, var, default, value, tmp_path, monkeypatch):
    if paths._IS_WINDOWS:
        pytest.skip("XDG paths are not used on Windows")
    monkeypatch.setenv("HOME", str(tmp_path))
    if value is None:
        monkeypatch.delenv(var, raising=False)
    else:
        monkeypatch.setenv(var, value)
    assert func() == Path(tmp_path).joinpath(*default, "konkikai")


@pytest.mark.parametrize(("func", "var", "default"), WIN_HOMES)
def test_windows_variable_is_used_when_set(func, var, default, tmp_path, monkeypatch):
    if not paths._IS_WINDOWS:
        pytest.skip("Windows AppData paths are only used on Windows")
    monkeypatch.setenv(var, str(tmp_path / "x"))
    assert func() == tmp_path / "x" / "konkikai"


@pytest.mark.parametrize("value", [None, "  "])
@pytest.mark.parametrize(("func", "var", "default"), WIN_HOMES)
def test_windows_default_when_unset_or_empty(func, var, default, value, tmp_path, monkeypatch):
    if not paths._IS_WINDOWS:
        pytest.skip("Windows AppData paths are only used on Windows")
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    if value is None:
        monkeypatch.delenv(var, raising=False)
    else:
        monkeypatch.setenv(var, value)
    assert func() == Path(tmp_path).joinpath(*default, "konkikai")


def test_files_live_in_their_xdg_homes(tmp_path, monkeypatch):
    """With XDG_* set (the usual test fixture), derived paths land under them."""
    if paths._IS_WINDOWS:
        pytest.skip("fixture uses XDG_* which Windows code ignores")
    cache = tmp_path / "cache" / "konkikai"
    data = tmp_path / "data" / "konkikai"
    state = tmp_path / "state" / "konkikai"

    assert relations._cache_path() == cache / "anime-relations.txt"
    assert catalog._catalog_path() == cache / "anilist_catalog.json"
    assert sessions._sessions_path() == data / "anilist_sessions.json"
    assert overrides._store_path() == data / "anilist_overrides.json"
    assert dual_server.cert_dir() == data / "certs"
    assert notifications._log_path() == state / "notifications.json"
    assert backend._loopback_port_path() == state / "loopback_port"
