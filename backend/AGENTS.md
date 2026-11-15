# Backend

Flask backend of a standalone Syncplay client.
It spawns and owns an mpv process,
joins a Syncplay room as a regular client that reports mpv's real state,
and exposes an HTTP API plus Server-Sent Events to the web UI.

See the repository root `AGENTS.md` for the overall picture.

One process, two listeners sharing the same state:
loopback HTTP for the host UI (requests tagged local),
and an optional LAN HTTPS listener on `:8080` with a self-signed certificate,
toggled from the UI.
`/api/capabilities` tells the frontend which of the two it is talking to.

## File layout

```
konkikai/
  __main__.py        CLI entry point (`konkikai`)
  backend.py         process lifecycle shared with the launcher
  logutil.py         logging helpers
  config.py          settings in `config.toml`, read and written with tomlkit
  paths.py           XDG config, cache, data and state directories
  migrate.py         `konkikai import-syncplay`: seed `config.toml` from `syncplay.ini`,
                     move files to their XDG directories
  web/               Flask app and routes (server.py), dual listeners, SSE hub,
                     notification log
  mpv/               mpv process manager, JSON IPC client, audio devices, thumbnails
  syncplay/          Syncplay protocol client, reading syncplay.ini for the import,
                     file matching, shared playlist markers, local-intent leases
  anilist/           AniList OAuth, sessions, title resolution and manual title mappings,
                     the single path from a playlist source to its show and progress target
                     (targets.py), watch-progress sync, shared user list collections
  media/             local media browser, SFTP/FTP search,
                     downloads with progress, pausing, a reorderable queue
                     and resumable partial files,
                     title parsing and resolving, next-item warmup,
                     episode candidates for the download picker
tests/               pytest suite (`mise run test`)
```

Some routes still fall back to `playerctl` (MPRIS) when mpv is not owned.
