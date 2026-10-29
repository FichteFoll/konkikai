# PlayerCTL — first-time setup

Control [playerctl](https://github.com/altdesktop/playerctl) / Syncplay from a phone or laptop browser. This app is the **web remote**, not the backend.

```
Phone / laptop browser
        │  HTTPS :8080
        ▼
   Vite (this repo)  ──proxy /api /thumb──►  Flask PlayerCTL-Web :5000  ──►  playerctl / mpv / …
```

You only expose **one** port on the LAN (8080). Flask stays on localhost.

---

You need working `playerctl` (and whatever players you use: mpv, Spotify, …) on that same machine.

---

## 2. This frontend

```bash
git clone <this-repo>
cd <this-repo>
npm install
```

With [mise](https://mise.jdx.dev/), `mise install` provides Node and mkcert,
and `mise tasks` lists `install`, `certs`, `dev` and `build`.
Cloned next to **PlayerCTL-Web**,
`mise run dev` in the backend repo starts Flask and this dev server together.

### Environment

Create `.env.local` (or export in the shell):

```bash
# Empty = same origin. Vite proxies /api and /thumb to Flask.
# Do NOT set http://127.0.0.1:5000 if you open the UI from a phone —
# 127.0.0.1 on the phone is the phone itself.
VITE_PLAYERCTL_API=
```

---

## 3. HTTPS certificates (recommended)

Browsers treat plain `http://192.168.x.x` as **insecure**. Without HTTPS you lose:

- Screen Wake Lock (“keep screen awake”)
- Clipboard paste button
- Reliable lock-screen media controls on some mobile browsers

### Install mkcert (once per machine)

| Platform | Command |
|----------|---------|
| macOS    | `brew install mkcert nss` then `mkcert -install` |
| Linux    | Follow [mkcert installs](https://github.com/FiloSottile/mkcert#installation), then `mkcert -install` |
| Windows  | `choco install mkcert` or use the released binary, then `mkcert -install` |

`mkcert -install` adds a **local CA** to your OS/browser trust store. It is only for development on machines you control.

### Generate certs for *every current IP*

```bash
npm run certs
# or: ./certs.sh
```

This writes:

```
certs/dev-cert.pem
certs/dev-key.pem
```

Vite loads them automatically (see `vite.config.ts`).

#### Do I need to regenerate when the IP changes?

**Yes, if the new IP is not already listed in the certificate.**

Typical cases:

| Situation | Action |
|-----------|--------|
| Same machine, Ethernet + Wi‑Fi both connected when you ran `certs` | Both IPs are already in the cert — **no** regen needed when switching |
| Laptop slept and DHCP gave a **new** Wi‑Fi address | Run `npm run certs` again, restart Vite |
| New network (café, travel) | Run `npm run certs` again |

The script always includes `localhost` / `127.0.0.1` and **all IPv4 addresses currently on the machine**, so if both Ethernet and Wi‑Fi are up when you generate, one cert covers both.

Optional: set a stable hostname (e.g. mDNS `my-laptop.local`) and add that name to the script’s domain list so IPs matter less.

### Phones and the mkcert CA

Desktop browsers on the same PC trust mkcert after `-install`. **Phones do not** get that automatically.

- **Android:** install the CA certificate from `mkcert -CAROOT` (file `rootCA.pem`) under *Settings → Security → Install a certificate → CA certificate*.  
- **iOS:** AirDrop/email `rootCA.pem`, install the profile, then enable full trust for it under *Certificate Trust Settings*.

Until the phone trusts the CA, Safari/Chrome will warn on first visit; you can continue (Wake Lock/clipboard may still be limited until the CA is trusted).

---

## 4. Run the remote

```bash
npm run dev
```

Open one of:

- `https://127.0.0.1:8080/` on the same machine  
- `https://<lan-ip>:8080/` from a phone (IP is printed in the Vite terminal)

Accept any certificate warning if you skipped phone CA install.

**Firewall:** allow inbound TCP **8080** on the laptop. You do **not** need to open 5000 on the LAN when using the proxy.

---

## 5. Static build

`npm run build:static` (or `mise run build`) writes a client-only SPA to `dist-spa/`.
PlayerCTL-Web serves it when `PLAYERCTL_WEB_WWW` points there;
`mise run serve` in the backend repo does both.

---

## 6. Everyday use

1. Start **PlayerCTL-Web** on :5000 (`python run.py --port 5000`; without `--port` it picks a random loopback port)  
2. Start **this app** (`npm run dev`)  
3. Open the HTTPS URL on your phone  
4. Pick a player, use transport + Syncplay playlist  

If the UI loads but nothing updates: Flask isn’t running, or `VITE_PLAYERCTL_API` still points at `127.0.0.1` while you’re on a phone — clear it and use the proxy.

If covers / API fail only on the phone: confirm you’re on **https://** and that Vite’s proxy target `http://127.0.0.1:5000` is reachable **on the laptop** (Flask up).

---

## 7. Optional: skip HTTPS

For localhost-only hacking:

```bash
rm -f certs/dev-cert.pem certs/dev-key.pem
npm run dev
```

Vite falls back to HTTP and logs a warning. Fine on `http://127.0.0.1:8080`; poor on a phone over the LAN.

---

## 8. CORS

With the Vite proxy and empty `VITE_PLAYERCTL_API`, the browser only talks to `:8080`. **`CORS(app)` on Flask is unnecessary** for that setup. Keep CORS only if something still calls `:5000` directly.
