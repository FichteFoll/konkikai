# Contributing to konkikai

This guide is for everyone who changes konkikai,
people and AI agents alike.
How konkikai works inside is described in [`docs/internals/`](docs/README.md#internals),
starting with the [architecture](docs/internals/architecture.md).

## Prerequisites

- [git](https://git-scm.com/) and [mise](https://mise.jdx.dev/),
  which installs the pinned Python, uv and Node versions from `mise.toml`
- [mpv](https://mpv.io/), which konkikai starts on every run
- optional tools for single features,
  listed under "Linux" in the [README](README.md#linux)

Python dependencies are declared in `backend/pyproject.toml` and locked in `backend/uv.lock`,
npm dependencies in `frontend/package.json` and `frontend/package-lock.json`.

```bash
mise trust          # allow the checkout's mise.toml
mise install        # Python, uv and Node
mise run install    # uv sync into backend/.venv, npm ci in frontend/
```

## Tasks

`mise tasks` lists every task with its description.
The main ones:

- `mise run install`: install the backend and frontend dependencies
- `mise run dev`: start Flask and the Vite dev server with live reload,
  see [Development server](#development-server)
- `mise run serve`: build the web UI and serve it from Flask on `http://127.0.0.1:5000`
- `mise run build`: build the web UI into `frontend/dist-spa/`
- `mise run test`: run the backend (pytest) and frontend (`node --test`) unit tests;
  `test:backend` and `test:frontend` run one side
- `mise run lint`: run `lint:backend` (ruff check and format check),
  `lint:frontend` (eslint and `tsc --noEmit`)
  and `lint:docs` (relative links in the Markdown files, `scripts/check-doc-links.py`)
- `mise run screenshots`: regenerate the documentation screenshots,
  see [Screenshots](#screenshots)

Tasks install what they need first,
so for example `mise run test` also syncs the dependencies.

## Development server

`mise run dev` starts:

- Flask on `http://127.0.0.1:5000`, with debug logging (`-v`)
- Vite on `http://127.0.0.1:5173` with live reload,
  which proxies `/api` and `/thumb` to Flask (`frontend/vite.config.ts`)

Open `http://127.0.0.1:5173/` for the host UI.
Closing mpv stops both.

`mise run serve` instead builds the web UI once
and serves it from Flask on `http://127.0.0.1:5000`,
as a user's installation does.

> [!NOTE]
> `dev` and `serve` both bind port 5000, so run only one at a time.
> If port 5000 is taken, Flask moves to a free port,
> which the Vite proxy does not follow.

The loopback listener is plain HTTP,
which browsers treat as a secure context,
so Wake Lock, the clipboard and media controls work there.
LAN addresses need HTTPS for these,
which is why the LAN listener on port 8080 uses a self-signed certificate
(see [LAN clients](docs/lan-clients.md)).

To try the remote UI, start the LAN listener from the host UI
and open `https://<lan-ip>:8080/` on another device.
Vite listens on loopback only,
so in `dev` LAN clients get the static build that `mise run dev` made at startup,
without live reload;
run `mise run build` to update it.
To start the LAN listener with every run,
set `KONKIKAI_LAN` in a `mise.local.toml` next to `mise.toml`,
a local file that is not committed:

```toml
[env]
KONKIKAI_LAN = "1"
```

The frontend reads its backend origin from `VITE_KONKIKAI_API`
(`frontend/src/lib/player/api.ts`).
Leave it unset or empty:
the frontend then sends its requests to the origin it was loaded from,
which is Flask itself, or the Vite dev server that proxies them to Flask.
A non-empty value is used as Flask's HTTP origin instead,
for example `http://127.0.0.1:5000`,
but the backend sends no CORS headers,
so requests from a page on another origin fail.

Command-line flags and environment variables such as `KONKIKAI_WWW`
are described in the [configuration reference](docs/configuration.md).

## Windows

The [Windows page](docs/windows.md) describes the portable package from the user's side.

### Running from a checkout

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
see [Command-line flags](docs/configuration.md#command-line-flags).

### Building the package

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

### Releasing

Publishing a GitHub Release runs the "Windows package" workflow
(`.github/workflows/windows-package.yml`).
It runs the backend tests, builds the package on `windows-latest`
and attaches `konkikai-windows-<tag>.zip` to the release.
Running the workflow by hand (`workflow_dispatch`)
produces the zip as a workflow artifact instead,
for a dry run without a release.

## Screenshots

The screenshots in `docs/images/` come from a headless Chromium
against a mock backend with invented data (`frontend/doc-screenshots/`).
`mise run screenshots` builds the web UI and regenerates all of them.
It needs Chromium or Chrome on `PATH`,
or the path of the browser binary in `CHROMIUM`.

Regenerate them when the UI changes visibly,
and commit them with that change.
When the change needs new API data,
extend the fixtures in `frontend/doc-screenshots/fixtures.ts`.

## Conventions

> [!CAUTION]
> Never run `npm run format` or `prettier --write` on existing frontend files:
> the code is not prettier-formatted, so this would reformat many unrelated files.

- Commit subjects complete the sentence "If applied, this commit will ...",
  in the imperative and without a conventional-commit prefix,
  for example "Rejoin the room when the Syncplay name changes".
- Add or update tests together with the change they cover:
  `backend/tests/` for the backend,
  `frontend/src/lib/player/*.test.ts` for the frontend logic.
- Backend: ruff checks and formats the code, configured in `backend/pyproject.toml`.
  Rules are referred to by name, not by code;
  see [Linting in `backend/AGENTS.md`](backend/AGENTS.md#linting).
- Frontend: the code is not formatted with prettier.
  Format by hand to match the surrounding code;
  `mise run lint:frontend` is the check.
- Docs: write Markdown with semantic line breaks
  (a line break after each sentence and clause)
  and ASCII punctuation only,
  so no em dashes, smart quotes or arrows.
  Call the two variants of the web UI the "host UI" and the "remote UI",
  and quote the UI's own labels.
  Put warnings and important asides in GitHub alerts
  (`> [!NOTE]`, `> [!TIP]`, `> [!IMPORTANT]`, `> [!WARNING]`, `> [!CAUTION]`),
  and keep them rare so they stand out.

## Documentation

A change of behaviour updates the docs in the same commit.
Each fact has one page that owns it,
and other pages link to that page instead of repeating it:

- the [README](README.md) for users: features, installation and first steps,
- the pages in [`docs/`](docs/README.md) for details:
  user guides, the configuration reference and the internals,
- this guide for development,
- the `AGENTS.md` files for AI agents.

[`docs/README.md`](docs/README.md) lists every page and what it covers.
Every `config.toml` key, command-line flag and environment variable
is described in [`docs/configuration.md`](docs/configuration.md) only.

`mise run lint:docs` checks that relative links and image paths resolve;
it does not check anchors.

## Internals

- [Architecture](docs/internals/architecture.md):
  the process, mpv, the two listeners, the event stream and the frontend state
- [Syncplay internals](docs/internals/syncplay.md):
  the protocol client, sync and the shared playlist
- [AniList internals](docs/internals/anilist.md):
  sessions, progress writes, title resolution and caches
- [Media internals](docs/internals/media.md):
  the media index, parsing, the download picker and downloads

The file layouts are in [`backend/AGENTS.md`](backend/AGENTS.md)
and [`frontend/AGENTS.md`](frontend/AGENTS.md).
