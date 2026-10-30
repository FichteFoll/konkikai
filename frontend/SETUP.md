# PlayerCTL — first-time setup

Control mpv / Syncplay from a phone or laptop browser.
This repo is the **web UI**;
the backend is PlayerCTL-Web.

```
Host browser   ── HTTP 127.0.0.1 ──►  Flask (PlayerCTL-Web)  ──►  mpv / Syncplay
Phone / laptop ── HTTPS :8080 ──────►  (LAN listener, started from the host UI)
```

The host UI is only reachable on loopback.
The LAN listener on :8080 is off until the host presses the LAN button,
and it serves the client UI only.

---

## 1. This frontend

```bash
git clone <this-repo>
cd <this-repo>
npm install
```

With [mise](https://mise.jdx.dev/), `mise install` provides Node,
and `mise tasks` lists `install`, `dev` and `build`.
Cloned next to **PlayerCTL-Web**,
`mise run dev` in the backend repo starts Flask and this dev server together.

### Environment

Leave `VITE_PLAYERCTL_API` empty (same origin).
Vite proxies `/api` and `/thumb` to Flask on `127.0.0.1:5000`,
and Flask serves the built SPA itself.

---

## 2. Development

`mise run dev` in the backend repo starts:

- Flask on `http://127.0.0.1:5000`
- Vite with live reload on `http://127.0.0.1:5173` (`npm run dev:static`)

Open `http://127.0.0.1:5173/` for the host UI.
Plain HTTP is fine there,
since browsers treat loopback as a secure context
(Wake Lock, clipboard and media controls work).

The LAN listener serves the last static build (`mise run build`) without live reload.

---

## 3. Static build

`npm run build:static` (or `mise run build`) writes a client-only SPA to `dist-spa/`.
PlayerCTL-Web serves it when `PLAYERCTL_WEB_WWW` points there;
`mise run serve` in the backend repo does both
and opens the host UI on `http://127.0.0.1:5000`.

---

## 4. LAN clients

Press the LAN button in the host UI,
then open `https://<lan-ip>:8080/` on the phone.

Browsers treat plain `http://192.168.x.x` as insecure,
so the LAN listener uses HTTPS with a self-signed certificate,
generated once under `$XDG_DATA_HOME/playerctl-web/certs`.
Accept the certificate warning on first visit.
The certificate covers the IPs present when it was generated;
delete the directory to regenerate it after an IP change.

**Firewall:** allow inbound TCP **8080** on the host.
