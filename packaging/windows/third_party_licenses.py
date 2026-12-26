"""Collect the licenses of everything in the Windows package."""

from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Iterable
from importlib.metadata import Distribution, distributions
from pathlib import Path

PACKAGING = Path(__file__).resolve().parent
ROOT = PACKAGING.parents[1]
_LICENSE_FILE = re.compile(r"(?:licen[cs]e|copying|notice)(?!.*\.pyc?$).*", re.IGNORECASE)


def write_licenses(target: Path, sources: Iterable[str]) -> None:
    """Fill `target`, given the source paths of all bundled files."""
    shutil.copytree(PACKAGING / "licenses", target)
    shutil.copy(ROOT / "LICENSE", target / "konkikai.txt")
    shutil.copytree(ROOT / "frontend" / "dist-spa" / "licenses", target / "web-ui")
    copy_package_licenses(sources, target / "python-packages")
    if sys.platform == "win32":
        shutil.copytree(ROOT / "build" / "curl" / "licenses", target / "curl", dirs_exist_ok=True)
        shutil.copy(Path(sys.base_prefix) / "LICENSE.txt", target / "python")


def copy_package_licenses(sources: Iterable[str], target: Path) -> None:
    """Copy the license files of the installed packages that `sources` belong to."""
    owners = {
        _normalized(dist.locate_file(file)): dist
        for dist in distributions()
        for file in dist.files or ()
    }
    used = {owner.name: owner for source in sources if (owner := owners.get(_normalized(source)))}
    # An editable install, whose license is not in its metadata.
    used.pop("konkikai", None)
    for name, dist in used.items():
        if not _copy_licenses(dist, target / name):
            sys.exit(f"{name} is bundled, but its installation has no license file")


def _copy_licenses(dist: Distribution, target: Path) -> bool:
    files = [
        file
        for file in dist.files or ()
        if file.parts[0].endswith(".dist-info") and _LICENSE_FILE.fullmatch(file.name)
    ]
    for file in files:
        # <name>.dist-info/[licenses/]<path>
        path = Path(*file.parts[2 if file.parts[1] == "licenses" else 1 :])
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(dist.locate_file(file), target / path)
    return bool(files)


def _normalized(path: object) -> str:
    return os.path.normcase(os.path.realpath(str(path)))
