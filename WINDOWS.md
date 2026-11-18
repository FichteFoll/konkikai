# Windows (proof of concept)

Advanced-user PoC. Packaging and installers are future work; the Arch
PKGBUILD repo stays Linux-only.

## Requirements

- Windows 10/11
- Python 3.11+
- Backend dependencies from `backend/pyproject.toml` (`pip install -e backend` in a venv)
- `mpv.exe` on `PATH`, or next to `scripts/konkikai-windows.py`
- Edge or Chrome (used in app mode)
- Built SPA: `cd frontend && npm ci && npm run build` (or set `KONKIKAI_WWW`)

## Run

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e backend
cd frontend; npm ci; npm run build; cd ..
python scripts\konkikai-windows.py
# DEBUG: -v or -d   TRACE (State/ping, IPC): -vv
python scripts\konkikai-windows.py -vv
```

Config and data land under `%APPDATA%\konkikai` and `%LOCALAPPDATA%\konkikai`.
Importing Syncplay settings looks at `%APPDATA%\syncplay.ini`.

mpv uses a private named pipe (`\\.\pipe\konkikai-mpv-<pid>`) with overlapped
I/O. Children are placed in a Job Object with `KILL_ON_JOB_CLOSE`.
System audio device control (pactl) is Linux-only.

## Packaged build (onedir)

On a Windows machine with Python, Node, and (for a complete runtime) mpv:

```powershell
python scripts\build-windows.py
# output: dist\konkikai\konkikai.exe
# copy mpv.exe next to konkikai.exe if it is not on PATH
```

`scripts\build-windows.py` builds the SPA, installs the backend + PyInstaller,
and runs `packaging\windows\konkikai.spec` (with `packaging\windows\konkikai.ico`).

Publishing a GitHub Release runs the **Windows package** workflow and uploads
`konkikai-windows-<tag>.zip` to that release; GitHub already attaches source
archives. `workflow_dispatch` still produces a dry-run artifact.

## Known gaps

- System audio device list / default / volume not implemented on Windows
- No installer / Start Menu entry / auto-bundled mpv
- SFTP search script remains optional and Unix-oriented

## Troubleshooting

- **Black browser window / module script MIME error**  
  Build the SPA (`frontend/dist-spa`). The backend forces `text/javascript`
  for static assets because Windows `mimetypes` often labels `.js` as
  `text/plain`, which Chromium rejects for `type="module"`.

## Search script (SFTP catalog)

`downloads.search_script` may be an absolute path or a name next to the
portable `.exe`. Python helpers (`.py`) need a real `python` or `py` on
PATH when running the frozen build — the app binary is not an interpreter.
Do not use `.bat`/`.cmd` (query quoting is unsafe); prefer `.py`.

