# PlayerCTL-Web-Front

React web UI of a standalone Syncplay client.
It controls the mpv instance and Syncplay room managed by the backend:
now playing, transport, shared playlist, room users and log, settings and AniList.

## Related repositories

| Repository | Role |
|------------|------|
| [PlayerCTL-Web](../PlayerCTL-Web) | Flask backend: Syncplay protocol, mpv ownership, HTTP listeners, AniList, media browsing |
| **PlayerCTL-Web-Front** (this one) | React SPA served by the backend |
| [Simulplay](../Simulplay) | Desktop launcher (Chromium app mode), Arch `PKGBUILD`, `.desktop` entry |

All data comes from the backend via `/api` and `/thumb`,
with live updates over Server-Sent Events (`/api/events`).
In development, Vite on `127.0.0.1:5173` proxies those paths to Flask on `:5000`,
usually started together through `mise run dev` in the backend repository.
`npm run build` writes a static SPA to `dist-spa/`,
which the backend serves itself.

A single build serves two audiences:
the host UI on the loopback listener
and the client UI for phones and laptops on the LAN HTTPS listener.
`/api/capabilities` reports which one is active,
and the UI renders conditionally on it.

See `SETUP.md` for setup and LAN details.

## File layout

```
src/
  main.tsx                    entry point, mounts AppShell
  components/player/          application UI (app-shell.tsx is the root)
    add-sheet/                adding media from local directories, FTP and search
    playlist/                 shared playlist with markers, drag and drop, selection
    settings/                 settings sheet: device, room, library, AniList and audio tabs
  components/ui/              shadcn-style primitives (Radix, Tailwind)
  lib/player/                 state and logic: zustand store, API client, event stream,
                              playlist editing and markers, AniList helpers, hooks
                              (`*.test.ts` run with `npm test`)
public/                       silent audio for media sessions, notification service worker
```
