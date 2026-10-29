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
mise run dev          # Flask on 127.0.0.1:5000 + Vite dev server on :8080
mise run serve        # build the SPA, serve it from Flask (random loopback port + LAN HTTPS :8080)
mise run test
```

`dev` and `serve` both bind :8080, so run only one at a time.
Packaging for Arch lives in Simulplay.
