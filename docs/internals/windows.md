# Windows development and packaging

How to run konkikai from a checkout on Windows,
build the portable package and release it.

The [Windows page](../windows.md) describes the portable package from the user's side.

## Running from a checkout

On Windows, with [uv](https://docs.astral.sh/uv/), Node and mpv:

```powershell
cd frontend; npm ci; npm run build; cd ..
uv run --project backend konkikai --app
```

This runs the same code as `konkikai.exe`,
except that it logs to the console
and finds mpv only on `PATH` or at the path set under Settings, Playback.
See [Command-line flags](../configuration.md#command-line-flags) for `--app` and the other flags.

## Building the package

On Windows, with uv and Node:

```powershell
uv run --no-project scripts\build-windows.py
```

The script builds the web UI (skip it with `--skip-frontend` when `frontend/dist-spa/` is current),
downloads curl to `build/curl/`,
and has uv install the backend and PyInstaller as locked in `backend/uv.lock`
and run `packaging/windows/konkikai.spec`,
which bundles the web UI, curl and `packaging/windows/konkikai.ico`.
Its entry point `packaging/windows/launcher.py` runs `konkikai --app`
with `konkikai.log` in place of the console.
The result is the onedir package `dist/konkikai/` with `konkikai.exe`.
Put `mpv.exe` next to it, or on `PATH`, to run it.

### The bundled curl

`packaging/windows/curl.toml` pins the x64 build from <https://curl.se/windows/>
with its checksum and the libraries in it.
`mise run update:curl` updates it to the current version.
That site deletes builds after a few curl versions,
and the package build then fails until the pin is updated.

### Licenses

`packaging/windows/third_party_licenses.py` fills the `licenses` folder of the package:

- `python-packages`: the license files of every installed package
  that PyInstaller bundled a file of.
  The build fails when one of them has no license file.
- `python`: the `LICENSE.txt` of the Python installation,
  and Python's list of software in its standard library,
  a copy of `Doc/license.rst` in Python's repository.
- `curl`: the licenses in curl's archive,
  the notice of the MinGW-w64 runtime, which the archive lacks,
  and a `README.txt` with the required acknowledgements
  and where to get the source of the Public Suffix List data (MPL 2.0).
- `web-ui`: `frontend/dist-spa/licenses/`, which Vite writes (`build.license`).
  Packages that only CSS imports are missing there
  and listed for `cssLicenses` in `frontend/vite.config.ts`.

The files that do not come from an installation or archive
are in `packaging/windows/licenses/`.

A notice is not enough for every license.
The LGPL and the MPL ask for source code, and the LGPL also for a replaceable library,
so the hooks in `packaging/windows/hooks/` bundle the unmodified paramiko and aniparse
as source files instead of compiled into `konkikai.exe`.
Check the license of a new dependency,
and of a library that an update adds to `curl.toml`.

## Releasing

1. `mise run release:prepare 1.1.0` sets the version,
   updates the [bundled curl](#the-bundled-curl)
   and moves the fragments of `changelog.d/`
   into a section of `CHANGELOG.md` with the current date.
   It stages everything it changes.
2. Review the new section and commit.
3. Tag the commit `v1.1.0`
   and push the branch and the tag.
4. The "Release" workflow (`.github/workflows/release.yml`)
   checks that the tag matches the version
   and that the changelog has a section for it,
   has the "Windows package" workflow test and build the package,
   and creates a draft release with the section as its text
   and `konkikai-windows-<tag>.zip` attached.
5. Review the draft on GitHub and publish it.

> [!NOTE]
> Before running the "Release" workflow again for the same tag,
> delete the draft of the earlier run.

Running the "Windows package" workflow (`.github/workflows/windows-package.yml`)
by hand (`workflow_dispatch`)
produces the zip as a workflow artifact,
for a dry run without a release.
