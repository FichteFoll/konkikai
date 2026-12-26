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
konkikai --app
```

This runs the same code as `konkikai.exe`,
except that it logs to the console
and finds mpv only on `PATH` or at the path set under Settings, Playback.
See [Command-line flags](../configuration.md#command-line-flags) for `--app` and the other flags.

## Building the package

On Windows, with Python and Node:

```powershell
python scripts\build-windows.py
```

The script builds the web UI (skip it with `--skip-frontend` when `frontend/dist-spa/` is current),
installs the backend and PyInstaller,
downloads curl to `build/curl/`,
and runs `packaging/windows/konkikai.spec`,
which bundles the web UI, curl and `packaging/windows/konkikai.ico`.
Its entry point `packaging/windows/launcher.py` runs `konkikai --app`
with `konkikai.log` in place of the console.
The result is the onedir package `dist/konkikai/` with `konkikai.exe`.
Put `mpv.exe` next to it, or on `PATH`, to run it.

### The bundled curl

`CURL_VERSION` and `CURL_SHA256` in `scripts/build-windows.py`
pin the x64 build and checksum shown on <https://curl.se/windows/>.
That site deletes builds after a few curl versions,
and the package build then fails until both are updated.

The licenses of curl and its libraries require their notices in the package.
The build takes them from curl's archive
and adds the files in `packaging/windows/licenses/curl/`:
the notice of the MinGW-w64 runtime, which the archive lacks,
and a `README.txt` with the required acknowledgements
and where to get the source of the Public Suffix List data (MPL 2.0).
When updating curl,
compare the libraries in its `BUILD-MANIFEST.txt` with those notices.

## Releasing

1. Update the [bundled curl](#the-bundled-curl) to the current version.
2. `mise run release:prepare 1.1.0` sets the version
   and moves the fragments of `changelog.d/`
   into a section of `CHANGELOG.md` with the current date.
   It stages everything it changes.
3. Review the new section and commit.
4. Tag the commit `v1.1.0`
   and push the branch and the tag.
5. The "Release" workflow (`.github/workflows/release.yml`)
   checks that the tag matches the version
   and that the changelog has a section for it,
   has the "Windows package" workflow test and build the package,
   and creates a draft release with the section as its text
   and `konkikai-windows-<tag>.zip` attached.
6. Review the draft on GitHub and publish it.

> [!NOTE]
> Before running the "Release" workflow again for the same tag,
> delete the draft of the earlier run.

Running the "Windows package" workflow (`.github/workflows/windows-package.yml`)
by hand (`workflow_dispatch`)
produces the zip as a workflow artifact,
for a dry run without a release.
