# konkikai

A standalone Syncplay client.
It spawns and owns an mpv process,
joins a Syncplay room as a regular client that reports mpv's real state,
and exposes an HTTP API plus Server-Sent Events to the web UI.
The web UI is a React single-page app served by the backend.

## Repository layout

| Path | Role |
|------|------|
| `backend/` | Flask backend: Syncplay protocol, mpv ownership, HTTP listeners, AniList, media browsing (see `backend/AGENTS.md`) |
| `frontend/` | React SPA, talks to the backend via `/api` and `/thumb` (see `frontend/AGENTS.md`) |

## Development

`mise run dev` starts Flask on `127.0.0.1:5000`
and Vite on `127.0.0.1:5173`,
which proxies `/api` and `/thumb` to Flask.
In production, Flask serves the built SPA from `KONKIKAI_WWW`.
`mise run test` runs both test suites,
`mise run lint` runs ruff on the backend
and the frontend checks.

One process, two listeners sharing the same state:
loopback HTTP for the host UI (requests tagged local),
and an optional LAN HTTPS listener on `:8080` with a self-signed certificate,
toggled from the UI.
`/api/capabilities` tells the frontend which of the two it is talking to.
