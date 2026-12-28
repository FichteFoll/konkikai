# Frontend

React web UI of a standalone Syncplay client.
It controls the mpv instance and Syncplay room managed by the backend:
now playing, transport, shared playlist, room users and log, settings and AniList.

See the repository root `AGENTS.md` for the overall picture.

All data comes from the backend via `/api` and `/thumb`,
with live updates over Server-Sent Events (`/api/events`).
In development, Vite on `127.0.0.1:5173` proxies those paths to Flask on `:5000`,
usually started together through `mise run dev` in the repository root.
`npm run build` writes a static SPA to `dist-spa/`,
which the backend serves itself.

A single build serves two audiences:
the host UI on the loopback listener
and the remote UI for phones and laptops on the LAN HTTPS listener.
`/api/capabilities` reports which one is active,
and the UI renders conditionally on it.

On remote clients below the `md` breakpoint,
the page shows now-playing with all playback controls.
A button at the right end of the volume row
opens the playlist in a full-screen sheet,
which closes with its chevron, by dragging its header down,
with Escape or with the browser's back button.
At `md` and wider,
the left column holds now-playing
and the playlist sits next to it.
Both views have a tabbed info panel
(Up next, Series, Chapters, Room, Tracks, Log; Up next only on narrow pages,
since the wide layout shows the playlist next to it),
between the title and the controls on narrow pages
and below the controls in the column.
On narrow remotes the page scrolls as a whole,
with the controls (including the playlist button) pinned to the bottom of the viewport.
The wide column scrolls as a whole, controls included.
The host UI has no playback controls;
the same info panel sits below its room panel,
with Log, Series, Chapters and Tracks.

See [`CONTRIBUTING.md`](../CONTRIBUTING.md) for the development setup
and [`docs/interface.md`](../docs/interface.md) for the UI as users see it.

## File layout

```
src/
  main.tsx                    entry point, mounts AppShell
  components/player/          application UI (app-shell.tsx is the root)
    add-sheet/                adding media from local directories, FTP and search
    info-panel/               info panel and its tabs, in the remote now-playing views and the host UI
    playlist/                 shared playlist with markers, drag and drop, selection
    settings/                 settings sheet: device, room, library, playback, AniList and audio tabs
  components/ui/              shadcn-style primitives (Radix, Tailwind)
  lib/player/                 state and logic: zustand store, API client, event stream,
                              playlist editing and markers, AniList helpers, hooks
                              (`*.test.ts` run with `npm test`)
public/                       silent audio for media sessions, notification service worker,
                              web app manifest (its PNG icons are rendered by `app-icons.ts` at build time),
                              favicon icons (`icons/`, one wheel per season)
```
