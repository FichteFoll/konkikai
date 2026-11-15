from pathlib import Path

import pytest

from konkikai import paths

HOMES = [
    (paths.config_dir, "XDG_CONFIG_HOME", (".config",)),
    (paths.cache_dir, "XDG_CACHE_HOME", (".cache",)),
    (paths.data_dir, "XDG_DATA_HOME", (".local", "share")),
    (paths.state_dir, "XDG_STATE_HOME", (".local", "state")),
]


@pytest.mark.parametrize(("func", "var", "default"), HOMES)
def test_variable_is_used_when_set(func, var, default, tmp_path, monkeypatch):
    monkeypatch.setenv(var, str(tmp_path / "x"))
    assert func() == tmp_path / "x" / "konkikai"


@pytest.mark.parametrize("value", [None, "  "])
@pytest.mark.parametrize(("func", "var", "default"), HOMES)
def test_default_when_unset_or_empty(func, var, default, value, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    if value is None:
        monkeypatch.delenv(var, raising=False)
    else:
        monkeypatch.setenv(var, value)
    assert func() == Path(tmp_path).joinpath(*default, "konkikai")
