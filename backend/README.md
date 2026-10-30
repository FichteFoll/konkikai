# PlayerCTL-Web

Web-based interface for playerctl & syncplay.

## Development

Requires [mise](https://mise.jdx.dev/)
and a checkout of PlayerCTL-Web-Front next to this repo
(or `FRONTEND_DIR` set in `mise.local.toml`).
Python dependencies are declared in `pyproject.toml` and locked in `uv.lock`.

```bash
mise install          # Python, uv
mise run install      # uv sync into .venv
mise run dev          # Flask on 127.0.0.1:5000 + Vite dev server on http://127.0.0.1:5173
mise run serve        # build the SPA and serve it from Flask on http://127.0.0.1:5000
mise run test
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
Packaging for Arch lives in Simulplay.
