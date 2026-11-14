# PlayerCTL-Web

Flask backend of a standalone Syncplay client.
It spawns and owns an mpv process,
joins a Syncplay room as a regular client that reports mpv's real state,
and exposes an HTTP API plus Server-Sent Events to the web UI.

## Related repositories

| Repository | Role |
|------------|------|
| **PlayerCTL-Web** (this one) | Backend: Syncplay protocol, mpv ownership, HTTP listeners, AniList, media browsing |
| [PlayerCTL-Web-Front](../PlayerCTL-Web-Front) | React SPA, talks to this backend via `/api` and `/thumb` |
| [Simulplay](../Simulplay) | Desktop launcher (Chromium app mode), Arch `PKGBUILD`, `.desktop` entry |

The frontend is expected as a sibling checkout (`FRONTEND_DIR` in `mise.toml`).
`mise run dev` starts Flask on `127.0.0.1:5000` and the frontend's Vite dev server,
which proxies `/api` and `/thumb` here.
In production, Flask serves the built SPA from `PLAYERCTL_WEB_WWW`.

One process, two listeners sharing the same state:
loopback HTTP for the host UI (requests tagged local),
and an optional LAN HTTPS listener on `:8080` with a self-signed certificate,
toggled from the UI.
`/api/capabilities` tells the frontend which of the two it is talking to.

## File layout

```
playerctl_web/
  __main__.py        CLI entry point (`playerctl-web`)
  backend.py         process lifecycle shared with the Simulplay launcher
  logutil.py         logging helpers
  web/               Flask app and routes (server.py), dual listeners, SSE hub,
                     notification log
  mpv/               mpv process manager, JSON IPC client, audio devices, thumbnails
  syncplay/          Syncplay protocol client, syncplay.ini read/write, file matching,
                     shared playlist markers, local-intent leases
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

Some routes still fall back to `playerctl` (MPRIS) when mpv is not owned;
this is where the project name comes from.
