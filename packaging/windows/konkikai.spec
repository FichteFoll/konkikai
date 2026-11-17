# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the Windows onedir package.
# Build from the repo root on Windows after the SPA is built:
#   pyinstaller packaging/windows/konkikai.spec
#
# Output: dist/konkikai/konkikai.exe (+ _internal/, optional www/)

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

SPECPATH = Path(SPECPATH).resolve()
ROOT = SPECPATH.parents[1]
BACKEND = ROOT / "backend"
SPA = ROOT / "frontend" / "dist-spa"
ENTRY = ROOT / "scripts" / "konkikai-windows.py"
ICON = SPECPATH / "konkikai.ico"
if not ICON.is_file():
    raise SystemExit(f"missing icon {ICON}")

datas = []
if (SPA / "index.html").is_file():
    datas.append((str(SPA), "www"))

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
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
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
    console=True,  # keep a console for logs; hide later if desired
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
