"""Tests for ``scripts/konkikai-windows.py``."""

from __future__ import annotations

import importlib.util
from importlib.metadata import version
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

LAUNCHER = Path(__file__).resolve().parents[2] / "scripts" / "konkikai-windows.py"


def load_launcher() -> ModuleType:
    spec = importlib.util.spec_from_file_location("konkikai_windows", LAUNCHER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_launcher_reports_the_package_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert load_launcher().main(["--version"]) == 0

    assert capsys.readouterr().out == f"konkikai-windows {version('konkikai')}\n"
