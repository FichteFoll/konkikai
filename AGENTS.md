# konkikai

A standalone Syncplay client.
It spawns and owns an mpv process,
joins a Syncplay room as a regular client that reports mpv's real state,
and exposes an HTTP API plus Server-Sent Events to the web UI.
The web UI is a React single-page app served by the backend.

Before changing anything, read the first three sections of [`CONTRIBUTING.md`](CONTRIBUTING.md):
the conventions, the documentation rules, and the checks and tasks.
Read its other sections, such as the development server or screenshots,
only when a task needs them.

## Repository layout

| Path | Role |
|------|------|
| `backend/` | Flask backend: Syncplay protocol, mpv ownership, HTTP listeners, AniList, media browsing (see `backend/AGENTS.md`) |
| `frontend/` | React SPA, talks to the backend via `/api` and `/thumb` (see `frontend/AGENTS.md`) |
| `docs/` | user guides and reference pages, `docs/internals/` for contributors (index in `docs/README.md`) |
| `changelog.d/` | one fragment per user-visible change, assembled into `CHANGELOG.md` on release (see `changelog.d/README.md`) |
| `scripts/` | Windows package build, the curl update for it, the doc link checker, the release notes extraction |

One process, two listeners sharing the same state:
loopback HTTP for the host UI (requests tagged local),
and an optional LAN HTTPS listener on `:8080` with a self-signed certificate,
toggled from the UI.
`/api/capabilities` tells the frontend which of the two it is talking to.

## Docs to update

A change of behaviour updates the page that owns it, in the same commit.
Other pages link to the owner instead of repeating it.
Backend paths below are relative to `backend/konkikai/`,
frontend paths to `frontend/src/`,
and `player/` stands for `frontend/src/components/player/`.

| Change in | Update |
|-----------|--------|
| anything that users notice | a fragment in `changelog.d/` (see [Changelog](CONTRIBUTING.md#changelog)) |
| `config.toml` keys, CLI flags, environment variables, file locations, Syncplay import (`config.py`, `__main__.py`, `paths.py`, `syncplay_import.py`) | `docs/configuration.md` |
| title parsing, series titles, name rules (`media/parse.py`, `media/series_titles.py`, `media/name_rules.py`) | `docs/file-names.md`, `docs/internals/media.md` |
| app window, Windows packaging, release workflow (`app_window.py`, `winwindow.py`, `scripts/`, `packaging/windows/`, `.github/workflows/`) | `docs/windows.md`, `docs/internals/windows.md`, `docs/configuration.md` |
| layouts, header, connection overlay, first-run import prompt, settings sheet (`player/app-shell.tsx`, `player/connection-overlay.tsx`, `player/local-room-panel.tsx`, `player/syncplay-import-prompt.tsx`, `player/confirm-dialog.tsx`, `player/audio-settings.tsx`, `player/tabbed-sheet.tsx`, `player/settings/`) | `docs/interface.md` |
| now playing, transport, seek bar, volume, info panel, media session, keyboard shortcuts (`player/now-playing.tsx`, `player/transport.tsx`, `player/seek-bar.tsx`, `player/volume-control.tsx`, `player/thumbnail.tsx`, `player/track-selects.tsx`, `player/track-picker.tsx`, `player/media-session-audio.tsx`, `player/info-panel/`, `player/use-now-playing-heading.ts`, `lib/player/use-keyboard-shortcuts.ts`, `lib/player/track-choices.ts`) | `docs/playback.md` |
| playlist rows, markers, selection, gestures, row menu (`player/playlist/`, `player/playlist-header.tsx`, `player/playlist-sheet.tsx`, `player/marker-dialog.tsx`, `player/media-links-menu.tsx`, `player/menu-parts.tsx`, `player/site-icons.tsx`, `player/playlist-tabs.tsx`, `lib/player/playlist-*`, `lib/player/subplaylists.ts`, `lib/player/list-editor.ts`, `lib/player/link-match.ts`) | `docs/playlist.md` |
| the add sheet (`player/add-sheet/`, `lib/player/add-sheet-*`) | `docs/adding-media.md` |
| join control, room users, room log (`player/room-join-control.tsx`, `player/room-users.tsx`, `player/room-sync-status.tsx`) | `docs/rooms.md`, `docs/interface.md` |
| Syncplay behaviour (`syncplay/`, `media/warmup.py`) | `docs/rooms.md`, `docs/internals/syncplay.md` |
| sub-playlist rooms, edits and the played move (`subplaylists/`) | `docs/playlist.md`, `docs/rooms.md`, `docs/internals/syncplay.md` |
| listeners, certificate, LAN route restrictions (`web/dual_server.py`, `web/server.py`) | `docs/lan-clients.md`, `docs/internals/architecture.md` |
| process model, SSE topics, frontend state flow (`backend.py`, `web/events.py`, `lib/player/store.ts`, `lib/player/event-stream.ts`, `lib/player/backend-sync.ts`, `lib/player/subplaylist-store.ts`, `lib/player/open-external.ts`, `lib/player/external-links.ts`) | `docs/internals/architecture.md` |
| mpv process, IPC and lifecycle (`mpv/manager.py`, `mpv/client.py`, `mpv/ipc.py`, `mpv/winpipe.py`) | `docs/internals/architecture.md`, and `docs/playback.md` or `docs/configuration.md` where users notice it |
| thumbnails and audio devices (`mpv/thumbnail.py`, `mpv/audio_devices.py`) | `docs/internals/media.md`, `docs/playback.md`, `docs/interface.md` |
| titles of links (`media/resolve_title.py`, `media/content_disposition.py`, `media/yt_dlp.py`) | `docs/configuration.md`, `docs/file-names.md`, `docs/anilist.md`, `docs/playlist.md`, `docs/internals/media.md` |
| AniList login, progress sync, matching, scores, notifications (`anilist/`, `web/notifications.py`, `player/anilist/`, `player/anilist-menu.tsx`, `player/anilist-accounts.tsx`, `player/anilist-token-field.tsx`, `player/anilist-icon.tsx`, `player/score-dialog.tsx`) | `docs/anilist.md`, `docs/internals/anilist.md` |
| played-time evaluation shared by AniList and the sub-playlists' played rule (`playback_progress.py`) | `docs/internals/anilist.md`, `docs/internals/syncplay.md` |
| SFTP, search script, downloads, candidates, media index (`media/`, `player/download-queue.tsx`, `player/downloads-button.tsx`) | `docs/downloads.md`, `docs/internals/media.md` |
| substantial visible UI changes | screenshots, at most once per branch and not in the same commit (see [Screenshots](CONTRIBUTING.md#screenshots)) |
| a new page or a page's scope | `docs/README.md` and the "Docs to update" table here |

## Project skill

`syncplay-upstream-check` (`.claude/skills/syncplay-upstream-check/SKILL.md`)
reviews the Syncplay releases since `SYNCPLAY_COMPAT_VERSION`
(`backend/konkikai/syncplay/client.py`)
and bumps that constant when nothing blocks it.
Use it when a server's MOTD calls the client outdated
or a new Syncplay release is out.
