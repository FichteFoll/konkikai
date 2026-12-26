# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the Windows onedir package.
# Build from the repo root on Windows after the SPA is built:
#   pyinstaller packaging/windows/konkikai.spec
#
# Output: dist/konkikai/konkikai.exe (+ _internal/, licenses/)

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

SPECPATH = Path(SPECPATH).resolve()
sys.path.insert(0, str(SPECPATH))
from third_party_licenses import write_licenses

ROOT = SPECPATH.parents[1]
BACKEND = ROOT / "backend"
SPA = ROOT / "frontend" / "dist-spa"
CURL = ROOT / "build" / "curl"  # from scripts/build-windows.py
ENTRY = SPECPATH / "launcher.py"
ICON = SPECPATH / "konkikai.ico"
if not ICON.is_file():
    raise SystemExit(f"missing icon {ICON}")

# `--version` reads the package metadata.
datas = copy_metadata("konkikai")
if (SPA / "index.html").is_file():
    datas.append((str(SPA), "www"))
if (CURL / "curl.exe").is_file():
    datas.append((str(CURL / "curl.exe"), "."))
elif sys.platform == "win32":
    raise SystemExit(f"missing {CURL}, build with scripts/build-windows.py")

hiddenimports = collect_submodules("konkikai")
# Flask / Werkzeug sometimes need an explicit touch for frozen builds.
hiddenimports += [
    "flask",
    "werkzeug",
    "tomlkit",
    "paramiko",
    "cryptography",
    "aniparse",
    "rapidfuzz",
]

a = Analysis(
    [str(ENTRY)],
    pathex=[str(BACKEND)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[str(SPECPATH / "hooks")],
    hooksconfig={},
    runtime_hooks=[],
    # Only needed to build cffi modules.
    excludes=["setuptools"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="konkikai",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # logs go to konkikai.log next to the exe
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="konkikai",
)

write_licenses(
    Path(coll.name) / "licenses",
    [source for toc in (a.scripts, a.pure, a.binaries, a.datas) for _, source, _ in toc],
)
