<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="media/konkikai-logo-dark.svg">
    <img alt="konkikai" src="media/konkikai-logo-light.svg" width="345">
  </picture>
</h1>

A standalone Syncplay client with a web UI:
a Flask backend that owns an mpv process,
and a React frontend to control it from a browser.
It runs on Linux and Windows.

The name 今期会 (*konkikai*) joins 今期 (*konki*), this anime season,
with 会 (*kai*), a gathering,
as a pun on 同期会 (*dōkikai*), where 同期 means synchronization.
The logo's wheel holds the four seasons, one quarter per anime cour,
and the favicon highlights the current one.

## Windows

Each GitHub Release carries a portable package, `konkikai-windows-<tag>.zip`.
Unpack it and run `konkikai.exe`,
which opens the UI in Edge or Chrome in app mode.
mpv is not bundled:
put `mpv.exe` next to `konkikai.exe`, on `PATH`,
or set its location under Settings, Library.
System audio device control is not available on Windows.
See `WINDOWS.md` for running from a checkout, building the package,
and the remaining gaps.

## Development

Requires [mise](https://mise.jdx.dev/).
Python dependencies are declared in `backend/pyproject.toml` and locked in `backend/uv.lock`,
npm dependencies in `frontend/package.json`.

```bash
mise install          # Python, uv, Node
mise run install      # uv sync into backend/.venv, npm ci in frontend/
mise run dev          # Flask on 127.0.0.1:5000 + Vite dev server on http://127.0.0.1:5173
mise run serve        # build the SPA and serve it from Flask on http://127.0.0.1:5000
mise run test
mise run lint
```

Both tasks open the host UI on loopback.
The LAN button in the UI starts the client UI on `https://<lan-ip>:8080`,
with a self-signed certificate stored in `certs/` (see [Files](#files)).
Set `KONKIKAI_LAN=1` (or pass `--lan`) to start it right away,
for example in `mise.local.toml` under `[env]`.
In `dev`, LAN clients get the last SPA build (`mise run build`) without live reload.
The loopback is plain HTTP because browsers treat it as a secure context,
while LAN addresses need HTTPS for Wake Lock, the clipboard and media controls.
`dev` and `serve` both bind :5000, so run only one at a time.
See `frontend/SETUP.md` for LAN client setup.

## Configuration

konkikai reads and writes `$XDG_CONFIG_HOME/konkikai/config.toml`
(`XDG_CONFIG_HOME` defaults to `~/.config`),
or `%APPDATA%\konkikai\config.toml` on Windows.
Set `KONKIKAI_CONFIG` to use another path.
Saving settings from the UI edits the file in place and keeps your comments.
Missing keys mean the default, and defaults are never written.
The example shows every key with its default or a sample value:

```toml
[syncplay]
server = "syncplay.pl:8999"        # "host:port"
name = "Anonymous"
room = "default"
saved_servers = ["host:port"]
saved_rooms = ["room"]
only_switch_to_trusted_domains = true
trusted_domains = ["youtube.com", "youtu.be"]

[media]
directories = ["/path"]            # unset: the effective download directory

[downloads]
ftp_host = ""
download_dir = "~/Downloads/konkikai"
rclone_rc_addr = "127.0.0.1:5572"
search_script = ""

[mpv]
path = ""                          # empty: next to konkikai.exe, then PATH
args = ""                          # extra command-line arguments

[anilist]
sync = true
position_percent = 50.0            # 0 < value <= 100
played_percent = 25.0              # 0 < value <= 100
```

Downloads go to `~/Downloads/konkikai` unless configured otherwise.
That directory is also the media directory while `media.directories` is not set.

These environment variables override the file:

| Variable | Overrides |
|----------|-----------|
| `FTP_HOST` or `SFTP_HOST` (the latter wins) | `downloads.ftp_host` |
| `FTP_DOWNLOAD_DIR` | `downloads.download_dir` |
| `RCLONE_RC_ADDR` | `downloads.rclone_rc_addr` (empty disables the refresh) |
| `KONKIKAI_SEARCH_SCRIPT` | `downloads.search_script` |

### Files

konkikai keeps its files in the XDG directory their nature calls for,
each under a `konkikai` subdirectory
(`XDG_CACHE_HOME`, `XDG_DATA_HOME` and `XDG_STATE_HOME`
default to `~/.cache`, `~/.local/share` and `~/.local/state`):

| File | Contents | Location |
|------|----------|----------|
| `config.toml` | configuration | `$XDG_CONFIG_HOME/konkikai` |
| `anime-relations.txt` | download of erengy/anime-relations, refetched weekly | `$XDG_CACHE_HOME/konkikai` |
| `anilist_catalog.json` | AniList catalog and title map | `$XDG_CACHE_HOME/konkikai` |
| `anilist_sessions.json` | AniList tokens per browser | `$XDG_DATA_HOME/konkikai` |
| `anilist_overrides.json` | manual title mappings | `$XDG_DATA_HOME/konkikai` |
| `certs/` | LAN listener certificate | `$XDG_DATA_HOME/konkikai/certs` |
| `notifications.json` | AniList notification log | `$XDG_STATE_HOME/konkikai` |
| `loopback_port` | last loopback port | `$XDG_STATE_HOME/konkikai` |

On Windows, `config.toml` lives in `%APPDATA%\konkikai`
and all other files in `%LOCALAPPDATA%\konkikai`,
so that certificates and tokens do not roam.
The cache may be deleted at any time.

### Migrating from Syncplay and PlayerCTL-Web

Earlier versions kept their settings in `~/.config/syncplay.ini`,
including a `[simulplay]` section,
and their data in `playerctl-web` directories.
Run once:

```bash
konkikai import-syncplay [--syncplay-config PATH] [--force]
```

In a checkout, `mise run import-syncplay` runs the same command
and passes these options through.

It first moves konkikai's files
from the `playerctl-web` directories under `$XDG_CONFIG_HOME` and `$XDG_DATA_HOME`
to the locations listed under [Files](#files).
An existing file is never overwritten:
a file whose target already exists stays where it is and is reported.
Then it seeds `config.toml` from the ini file
(`~/.config/syncplay.ini`, or `%APPDATA%\syncplay.ini` on Windows,
unless `--syncplay-config` is given).
The files are moved even if the command then refuses
to replace an existing `config.toml`, which requires `--force`.
konkikai does not read `syncplay.ini` after that.
