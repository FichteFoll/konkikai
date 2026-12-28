# Backend

Flask backend of a standalone Syncplay client.
It spawns and owns an mpv process,
joins a Syncplay room as a regular client that reports mpv's real state,
and exposes an HTTP API plus Server-Sent Events to the web UI.

See the repository root `AGENTS.md` for the overall picture
and [`docs/internals/`](../docs/README.md#internals) for how the backend works.

One process, two listeners sharing the same state:
loopback HTTP for the host UI (requests tagged local),
and an optional LAN HTTPS listener on `:8080` with a self-signed certificate,
toggled from the UI.
`/api/capabilities` tells the frontend which of the two it is talking to.

## File layout

```
konkikai/
  __main__.py        CLI entry point (`konkikai`)
  backend.py         process lifecycle
  app_window.py      the host UI in a browser window of its own (`--app`)
  winjob.py          Windows job object that ends mpv and the browser with konkikai
  winwindow.py       noticing on Windows when the browser window is closed
  logutil.py         logging helpers
  config.py          settings in `config.toml`, read and written with tomlkit
  paths.py           XDG config, cache, data and state directories
  playback_progress.py  played time and progress rule of the current item, shared by AniList and sub-playlists
  syncplay_import.py  map Syncplay's syncplay.ini to config.toml keys for the UI's import
  web/               Flask app and routes (server.py), dual listeners, SSE hub,
                     notification log
  mpv/               mpv process manager, JSON IPC client, audio devices, thumbnails
  syncplay/          Syncplay protocol client, reading syncplay.ini for the import,
                     file matching, shared playlist markers, local-intent leases,
                     the authors of own writes until their echo arrives (own_writes.py)
  subplaylists/      sub-playlists in hidden Syncplay rooms: metadata, entry matching, idle connections,
                     the manager, played moves, routes
  anilist/           AniList OAuth, sessions, title resolution and manual title mappings,
                     the single path from a playlist source to its show and progress target
                     (targets.py), watch-progress sync, shared user list collections,
                     cached media details for the now-playing panel (details.py)
                     score formats and their native ranges (scores.py):
                     POINT_100 0-100, POINT_10_DECIMAL 0-10 with one decimal,
                     POINT_10 0-10, POINT_5 0-5, POINT_3 0-3, 0 meaning no score
  media/             local media browser,
                     a shared index of the files under the media directories,
                     title parsing and resolving,
                     file name rules applied before aniparse,
                     known series titles passed to aniparse,
                     next-item warmup,
                     episode candidates for the download picker
    sftp/            SFTP browsing, search and downloads
      settings.py    config readers: host, download directory, limits, search script and folder
      connection.py  endpoint, shared paramiko session, remote paths
      credentials.py the login: username setting, system keyring, `.netrc`
      curl.py        finding a curl with SFTP support
      listing.py     folder listings with their cache
      search.py      `unified_search` and the search script
      index.py       the built-in search: an in-memory index of the server's video files
      downloads.py   download queue with progress, pausing, reordering and partial files
      routes.py      the `/api/ftp/*` routes
tests/               pytest suite (`mise run test`)
```

## Linting

`mise run lint:backend` runs `ruff check` and `ruff format --check`,
configured in `pyproject.toml`.
Rules are selected by category
(`correctness`, `suspicious`, `complexity`, `performance`, `style` and `pedantic`)
plus individual rules by name;
never add linter-code prefixes such as `"E"` or `"PTH"`.
`formatting` stays off because the formatter runs,
and `restriction` rules are picked individually.
Refer to individual rules by name rather than by code,
both in the configuration and in suppression comments,
which use `# ruff: ignore[<rule-name>]` instead of `# noqa`.
Categories and rule names require ruff's preview mode,
which is enabled for the linter.
