# Windows development and packaging

How to run konkikai from a checkout on Windows,
build the portable package and release it.

The [Windows page](../windows.md) describes the portable package from the user's side.

## Running from a checkout

On Windows, with Python 3.14, Node and mpv:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e backend
cd frontend; npm ci; npm run build; cd ..
python scripts\konkikai-windows.py
```

`scripts/konkikai-windows.py` starts the backend,
opens the host UI in Edge or Chrome in app mode,
and stops konkikai when that window closes.
It finds mpv on `PATH`, next to the script or in the repository root,
or uses the path set under Settings, Library.
It takes the same logging flags as `konkikai.exe`,
see [Command-line flags](../configuration.md#command-line-flags).

## Building the package

On Windows, with Python and Node:

```powershell
python scripts\build-windows.py
```

The script builds the web UI (skip it with `--skip-frontend` when `frontend/dist-spa/` is current),
installs the backend and PyInstaller,
and runs `packaging/windows/konkikai.spec`,
which bundles the web UI and `packaging/windows/konkikai.ico`.
The result is the onedir package `dist/konkikai/` with `konkikai.exe`.
Put `mpv.exe` next to it, or on `PATH`, to run it.

## Releasing

Publishing a GitHub Release runs the "Windows package" workflow
(`.github/workflows/windows-package.yml`).
It runs the backend tests, builds the package on `windows-latest`
and attaches `konkikai-windows-<tag>.zip` to the release.
Running the workflow by hand (`workflow_dispatch`)
produces the zip as a workflow artifact instead,
for a dry run without a release.
