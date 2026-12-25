# Architecture

How the konkikai process is put together,
how the web UI talks to it,
and where the host UI and the remote UI are told apart.
For the file layouts see [`backend/AGENTS.md`](../../backend/AGENTS.md)
and [`frontend/AGENTS.md`](../../frontend/AGENTS.md);
for setting up a development checkout see [`CONTRIBUTING.md`](../../CONTRIBUTING.md).

## One process

konkikai is a single Python process.
`konkikai.backend.Backend` owns its lifetime
and is used by both entry points,
the `konkikai` command (`konkikai/__main__.py`)
and the Windows launcher (`scripts/konkikai-windows.py`).
`Backend.start()`, in this order:

1. starts mpv (`mpv/manager.py`),
   logging an error instead of failing when mpv does not start,
   so that the UI is still reachable to fix the mpv path;
2. looks for partial downloads left from the last run, on a thread of its own;
3. starts the Syncplay client (`init_syncplay` in `konkikai/__init__.py`),
   after mpv, since it reports mpv's real state;
4. binds the loopback listener and, when asked to, the LAN listener.

All of them share the module-level state of the one process:
the Syncplay connection, the mpv client, the event hub,
the AniList sessions and the download queue.
There is no database and no worker process.

### mpv ownership and lifecycle

`MpvManager` spawns one mpv with
`--input-ipc-server=<endpoint> --idle=yes --force-window=yes --keep-open=yes --no-terminal`,
followed by the user's `mpv.args` without the protected flags
(`_PROTECTED_MPV_FLAGS`; see [configuration](../configuration.md) for the setting).
The endpoint is a Unix socket `konkikai-mpv-<pid>.sock` under `XDG_RUNTIME_DIR`,
or the named pipe `\\.\pipe\konkikai-mpv-<pid>` on Windows.
`start()` waits up to 8 s for the endpoint to appear
and then exports it as `MPV_IPC_SOCKET` in the backend's environment.
All IPC goes through one persistent connection,
`mpv/client.py` `MpvClient`,
which observes a fixed set of properties, caches their values
and hands every change to its subscribers on a dispatch thread;
`mpv/ipc.py` builds the commands and HTTP routes on top of it.

mpv and the backend share one lifetime:

- A watch thread waits for the mpv process.
  When mpv exits, for whatever reason,
  `Backend._on_mpv_exit` requests the shutdown of the backend.
  Closing the mpv window therefore stops konkikai.
- SIGINT and SIGTERM request the same shutdown.
- `Backend.stop()` first ends every event stream with a `shutdown` event
  (waiting up to `_EVENTS_SHUTDOWN_TIMEOUT_S`, 1 s, for its delivery),
  then stops the downloads (keeping their partial files) and the SFTP session,
  leaves the Syncplay room, so that mpv shutting down is not reported to it,
  stops both listeners,
  and finally stops the mpv client and terminates mpv.
- On POSIX, mpv runs in its own session;
  `MpvManager.stop()` sends SIGTERM to its process group
  and SIGKILL after a 2 s grace period.
- On Windows, a dying parent does not take its children along.
  The launcher creates a Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`
  (`konkikai/winjob.py`),
  and mpv and the app-mode browser window are assigned to it,
  so that Windows ends both when the konkikai process goes away.
  The launcher also shuts the backend down when the browser window exits,
  unless it exited with code 0 within 3 s
  (a literal in `_watch` in `scripts/konkikai-windows.py`),
  which usually means it handed the window to a browser that was already running.

## Two listeners

`web/dual_server.py` `DualServer` serves the one Flask app (`web/server.py`)
on two werkzeug servers, each on its own thread:

- **Loopback**: plain HTTP on `127.0.0.1`, always running.
  The port comes from `--port` and the sticky saved port
  (`Backend._start_loopback_sticky`; see [configuration](../configuration.md)).
- **LAN**: HTTPS on `0.0.0.0:8080` (`LAN_PORT`),
  started and stopped at runtime through `POST /api/lan`,
  or at startup by `--lan` or `KONKIKAI_LAN`.
  `ensure_self_signed_cert` generates the certificate once
  under the data directory's `certs/`,
  valid for 3650 days,
  with `localhost`, `127.0.0.1`, the host name and the LAN IPv4 addresses
  found at generation time as subject alternative names.
  Stopping the listener also closes the event streams of LAN clients
  (`EventHub.close_subscriptions(local=False)`),
  which would otherwise keep running.
  The user's side of this is in [LAN clients](../lan-clients.md).

Each server wraps the app in `_TaggingMiddleware`,
which writes `"local"` or `"lan"` into the WSGI environ
under `ENV_KEY` (`konkikai.listener`).
`is_local_request()` reads that tag.
It is the only test for "is this the host":
it depends on which socket accepted the connection,
never on the `Host` header, the peer address or anything else a client sends.

### Host checks

`_host_allowlist_loopback` in `web/server.py` runs before every request
on the loopback listener
and answers 400 unless the `Host` header names
`127.0.0.1`, `localhost` or `::1`.
This protects the host UI against DNS rebinding:
a web page on another origin that resolves its own name to 127.0.0.1
cannot reach the API with its own `Host`.
The LAN listener has no Host check;
it is open to everyone on the network by design,
and its requests are never tagged local.

`POST /api/open_url`, which opens a link in the host's default browser,
has additional guards in `_open_url_guard`:
the request must be local, of type `application/json`
(which forces a CORS preflight on cross-origin callers),
must not be cross-site by `Sec-Fetch-Site`,
and an `Origin`, when present, must be one of the loopback names.

External links, such as the row menu's lookups and "Open on AniList",
are plain `<a href>` anchors that the browser follows itself.
Only in the host UI's app-mode window
`handleExternalLinkClick` (`lib/player/open-external.ts`)
sends primary and middle clicks to `/api/open_url` instead,
because the app-mode browser would otherwise open them in a window of its own profile.

### `/api/capabilities`

The frontend is one build for both audiences
and asks `GET /api/capabilities` which one it is talking to:

```json
{
  "ok": true,
  "local": true,
  "can_open_url": true,
  "lan": { "running": false, "port": 8080 },
  "loopback_port": 5000
}
```

`local` and `can_open_url` are both `is_local_request()`;
`loopback_port` is only sent to local requests.
`backend-sync.ts` stores `local` as `isLocal` in the zustand store,
which starts out `false`, so a page renders as the remote UI
until the answer arrives.

## Where LAN restrictions are enforced

The UI hides host-only controls when `isLocal` is false,
but that is a convenience:
every restriction is enforced by the backend,
with `is_local_request()` in the route.
Rejected requests get a 403 with an `error` naming what only the host may change.
At base the host-only routes are:

- `POST /api/lan` (start or stop the LAN listener)
- `POST /api/open_url`
- `POST /api/media_directories`, `POST /api/name_rules`, `POST /api/series_titles`
- `POST /api/syncplay_name`
- `GET` and `POST /api/import_syncplay`
- `POST /api/syncplay_recent_rooms` (the saved server/room pairs)
- `POST /api/trusted_domains`
- `POST /api/settings` with `anilistSync`
  or any of the library keys in `LIBRARY_KEYS`
  (`ftpHost`, `ftpDownloadDir`, `searchScript`, `ftpIndexRoot`, `maxConcurrentDownloads`,
  `downloadSpeedLimit`, `mpvPath`, `mpvArgs`)
- in `anilist/sync.py`:
  `GET /api/anilist/accounts`,
  `POST /api/anilist/accounts/<id>/sync`
  and `POST /api/anilist/accounts/<id>/remove`

Some routes are open to both but behave differently:
`POST /api/anilist/sync` switches an account on for good from the host,
while a remote "on" only holds the account for the requesting tab
(see [AniList internals](anilist.md)),
and `POST /api/series_titles/add` is deliberately open to LAN clients,
since the AniList match dialog offers it to everyone.
Everything else is open to LAN clients:
playback control, the playlist, joining another room or server,
the AniList progress percentages in `/api/settings`,
and the AniList login of a browser.
The user-facing summary is in [LAN clients](../lan-clients.md).

## The event stream

`GET /api/events` is a Server-Sent Events stream
fed by the hub in `web/events.py`
(its module docstring has the design notes).
Each topic is registered with a producer that returns the topic's current JSON value;
`_register_event_topics` in `web/server.py` registers:

| Topic | Value |
|-------|-------|
| `status` | the playback status of mpv, as `GET /api/status` |
| `tracks` | audio and subtitle tracks, as `GET /api/mpv/tracks` |
| `chapters` | chapters, as `GET /api/mpv/chapters` |
| `playlist` | the shared playlist, its current item and the display fields of its entries (`displays`) |
| `room` | `_room_payload(80)`: room, server, users, MOTD, last pause and the last 80 log lines |
| `sync` | the latest Syncplay ping exchange (`get_sync_status`) |
| `anilist` | revision counters of the AniList sessions, user lists and mappings, and whether progress updates are on |
| `downloads` | `downloads.downloads_snapshot()` |
| `notifications` | the newest notification `seq`; tabs then read `GET /api/notifications` |
| `parsing` | the revision of the parse settings (file name rules, series titles, catalog titles) |
| `subplaylists` | the sub-playlists of the room and the contents of the connected ones, as `GET /api/subplaylists` |

Code that changes state calls `notify(topic, ...)`,
which only marks the topics dirty.
One worker thread runs the producers outside the hub's lock,
serialises the result
and queues it on every subscription,
skipping a value equal to the last one sent,
except for `status`, whose position changes on every computation.
The `status`, `tracks` and `chapters` topics are marked dirty
by the mpv events and properties that affect them (`mpv_event_topics`).
`register` also accepts `local_only` for topics that only the host may see;
no topic uses it at base.

A stream:

1. starts with `retry: 2000`, the reconnect delay `EventSource` should use
   (a literal in `event_stream` in `web/server.py`);
2. sends a `topics` event listing the topics this client receives
   and the stream's id (`{"topics": [...], "stream": "<id>"}`, a fresh `uuid4` hex per subscription);
3. sends the current value of every topic:
   the last value sent for deduplicated topics,
   a fresh producer run for `status` and for topics never computed yet;
4. then sends each change as an event named after its topic;
5. writes a `: keepalive` comment after `KEEPALIVE_S` (15 s) without an event,
   which is also how werkzeug notices a client that has gone away;
6. ends with a `shutdown` event when the backend stops.

Limits:
each subscription has a queue of `_QUEUE_SIZE` (64) events,
and a subscriber whose queue is full is dropped instead of blocking the others;
its `EventSource` reconnects and gets a fresh snapshot.
Each stream holds a werkzeug thread,
so a remote address may have at most `MAX_STREAMS_PER_REMOTE` (8) streams;
a new one closes the oldest stream of that address.
One stream per tab with named events, rather than one per topic,
keeps a tab within the about six HTTP/1.1 connections a browser allows per origin,
which matters on the LAN listener.

The stream id lets a tab tie state to its stream.
`EventHub.has_stream(id)` tells whether a stream is open,
and close listeners (`add_close_listener`) are called with the id once it ended.
The sub-playlist a tab shows is such a view:
the tab posts `{"stream": <id>, "list": <list id or null>}` to `POST /api/subplaylists/view`
whenever its shown tab changes (404 `unknown_stream` for an id the hub does not know),
and the view ends when the stream closes.
A client that polls instead renews a view with each `GET /api/subplaylists?view=<id>`,
which lasts 60 s.
See [Sub-playlists](syncplay.md#sub-playlists) for what a view keeps connected.

### How the frontend consumes it

- `frontend/src/lib/player/event-stream.ts` owns the `EventSource`.
  It tracks whether the stream is open and which topics it delivers,
  dispatches each event to the listeners of its topic (`subscribeTopic`),
  keeps the stream id that the `topics` event carries (`currentStreamId`, null while closed),
  and reconnects after `RECONNECT_MS` (5 s)
  when the browser gave up after an HTTP error,
  for example the dev proxy's 502 while Flask is down.
- `frontend/src/lib/player/backend-sync.ts` starts the sync once per page:
  it fetches the capabilities,
  applies `status`, `playlist` and `chapters` events
  to the zustand store in `frontend/src/lib/player/store.ts`.
  The `displays` of a `playlist` event set the title,
  episode and second line of each row (`playlistFromPayload` in `playlist-items.ts`).
  On a `shutdown` event it sets `backendOnline` false and `backendStopped`,
  which shows the "konkikai has stopped" overlay.
- `backend-sync.ts` also applies `subplaylists` events
  to the sub-playlist store (`subplaylist-store.ts`),
  which parses them with `parseSubplaylistsSnapshot` (`subplaylists.ts`)
  and builds the rows of every sub-playlist the snapshot carries.
  Without the stream it polls `GET /api/subplaylists` every 12 s,
  passing the shown sub-playlist as `view`,
  which renews the backend's poll view of that list.
- `useSubplaylistView` (`use-subplaylist-view.ts`) posts `POST /api/subplaylists/view`
  with the stream id and the shown list (null for the main playlist)
  whenever either changes,
  so that the backend keeps the shown sub-playlist's room connected
  until the stream closes.
- The other topics are consumed where they are shown:
  the room snapshot hook (`use-room-snapshot.ts`) for `room`,
  the room sync status for `sync`,
  the downloads button for `downloads`,
  the AniList hooks for `anilist`,
  the notification log for `notifications`,
  the track selects for `tracks`,
  the AniList row info (`use-anilist-row-info.ts`)
  and the library settings tab (`library-tab.tsx`) for `parsing`.
- The consumers of `room`, `sync`, `downloads` and `tracks`
  poll their REST route instead
  while the stream is closed or does not list their topic (`shouldPollTopic`),
  and stop polling while the page is hidden.
  `backend-sync.ts` polls status every 3 s without the stream,
  and every 30 s with it, so that drift no event reports still re-anchors the clock;
  playlist (12 s) and chapters (4 s) are only polled without the stream
  (literals in `retimePolls`).
  A hidden tab closes its stream;
  becoming visible again refreshes status, playlist and chapters right away
  and reopens it.
- Three failed status or playlist polls in a row (`notePollFailure`)
  also set `backendOnline` false,
  which shows the "Reconnecting to backend..." overlay.

## Serving the frontend

`npm run build` writes the SPA to `frontend/dist-spa/`.
Flask serves it itself from the directory `_www_root` in `web/server.py` finds,
`KONKIKAI_WWW` or one of its fallbacks
(see [configuration](../configuration.md)).
`static_frontend` serves files under that root
with explicit MIME types (`_STATIC_MIME`),
since Windows often maps `.js` to `text/plain`,
which makes module scripts fail and leaves a black window.
Unknown paths fall back to `index.html` for navigations,
but not for asset suffixes, which answer 404.
Without a built frontend, `/` answers a short JSON note instead.

Both listeners serve the same files,
and the host UI and the remote UI differ only by `isLocal`.

## Development proxying

In development, `mise run dev` starts Flask on `127.0.0.1:5000`
and Vite on `127.0.0.1:5173` (`frontend/vite.config.ts`).
Vite proxies `/api` and `/thumb` to Flask with `changeOrigin`,
so Flask sees `Host: 127.0.0.1:5000`
and the requests arrive on the loopback listener as local requests:
the page on port 5173 is the host UI.
The frontend's API base can be overridden with `VITE_KONKIKAI_API`
(see [`CONTRIBUTING.md`](../../CONTRIBUTING.md)).
Vite listens on loopback only,
so LAN clients get the SPA that `mise run dev` built at startup
from Flask's LAN listener, without live reload.
The setup itself is described in [`CONTRIBUTING.md`](../../CONTRIBUTING.md).
