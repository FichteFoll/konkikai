# konkikai

A standalone Syncplay client with a web UI:
a Flask backend that owns an mpv process,
and a React frontend to control it from a browser.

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
with a self-signed certificate stored under `$XDG_DATA_HOME/playerctl-web/certs`.
Set `PLAYERCTL_WEB_LAN=1` (or pass `--lan`) to start it right away,
for example in `mise.local.toml` under `[env]`.
In `dev`, LAN clients get the last SPA build (`mise run build`) without live reload.
The loopback is plain HTTP because browsers treat it as a secure context,
while LAN addresses need HTTPS for Wake Lock, the clipboard and media controls.
`dev` and `serve` both bind :5000, so run only one at a time.
See `frontend/SETUP.md` for LAN client setup.
