"""Collecting the licenses for the Windows package."""

from __future__ import annotations

import importlib.util
from importlib.metadata import PathDistribution
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "packaging" / "windows" / "third_party_licenses.py"
spec = importlib.util.spec_from_file_location("third_party_licenses", SCRIPT)
third_party_licenses = importlib.util.module_from_spec(spec)
spec.loader.exec_module(third_party_licenses)


@pytest.fixture
def install(tmp_path, monkeypatch):
    """Creates installed packages with the given files."""
    distributions = []
    monkeypatch.setattr(third_party_licenses, "distributions", lambda: distributions)

    def create(name: str, *files: str) -> Path:
        info = tmp_path / f"{name}-1.0.dist-info"
        files = (*files, f"{info.name}/METADATA")
        for file in files:
            path = tmp_path / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(file, encoding="utf-8")
        (info / "METADATA").write_text(f"Name: {name}\nVersion: 1.0\n", encoding="utf-8")
        (info / "RECORD").write_text("".join(f"{file},,\n" for file in files), encoding="utf-8")
        distributions.append(PathDistribution(info))
        return tmp_path

    return create


def test_only_bundled_packages_are_collected_with_all_their_licenses(install, tmp_path):
    install(
        "used",
        "used/core.py",
        "used/license.py",
        "used-1.0.dist-info/licenses/LICENSE",
        "used-1.0.dist-info/licenses/LICENSE.APACHE",
        "used-1.0.dist-info/licenses/vendor/COPYING.txt",
    )
    site = install("unused", "unused/core.py", "unused-1.0.dist-info/LICENSE")
    target = tmp_path / "out"

    third_party_licenses.copy_package_licenses(
        [str(site / "used" / "core.py"), "/usr/lib/python3/json/__init__.py", ""], target
    )

    files = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())
    assert files == ["used/LICENSE", "used/LICENSE.APACHE", "used/vendor/COPYING.txt"]


def test_a_bundled_package_without_a_license_stops_the_build(install, tmp_path):
    site = install("bare", "bare/core.py")

    with pytest.raises(SystemExit, match="bare"):
        third_party_licenses.copy_package_licenses(
            [str(site / "bare" / "core.py")], tmp_path / "out"
        )
