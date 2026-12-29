# Syncplay internals

How konkikai's Syncplay client behaves,
with the constant or function behind each value.
Unless noted otherwise, names refer to `SyncplayConnection`
in `backend/konkikai/syncplay/client.py`.
The user's view of the same behaviour is in [rooms](../rooms.md)
and [playlist](../playlist.md).

konkikai is a regular Syncplay client
that reports the real state of the mpv it owns.
Unlike the official client it has no player-relative "follow the room" mode:
the local mpv is the authority for what this client reports,
and room changes reach mpv only through the rules below.

## Threads

The protocol is line-delimited JSON over TCP (`JsonProtocolConnection`).
`start()` runs these threads:

- `syncplay-recv`: connects, reads messages
  and answers every `State` ping right away on this thread,
  because a late reply gets the client dropped by the server.
  All other messages go to a queue.
- `syncplay-proc`: handles the queued messages (`_process_message`).
- `syncplay-load`: loads the current item into mpv (`_mpv_load_current`).
  Resolving a path can walk the media directories,
  and opening a file on a network share can take many seconds,
  so neither may run on the ping path.
  Requests are coalesced: a burst of them loads once.
- `syncplay-mpv`: handles mpv events from the mpv client (`_on_mpv_event`).
- `syncplay-list`: requests the user `List` every 15 s
  (a literal in `_list_refresh_loop`), so departed users leave the UI.

Seeks to the room head (`_request_join_seek`), EOF advances,
waits for missing files and next-item warmups run on short-lived threads of their own.
`_mpv_state_lock` serialises the reported baseline with the mpv writes it describes,
and IPC calls on the ping path use short timeouts.

Messages carry the connection generation they were received in;
a teardown bumps `_conn_generation`,
and messages of an old connection are dropped.

## Hello and features

`_connect_and_hello` sends:

- `username`: the configured name.
  If the server answers the Hello with an `Error`, for example because the name is taken,
  and the name does not already end in `_`,
  it retries once with a trailing `_`, as the official client does.
  The fallback is only used for that connection;
  every reconnect starts from the configured name (`original_name`).
- `version`: `"1.2.255"`, the protocol version field the official client sends.
- `realversion`: `SYNCPLAY_COMPAT_VERSION` (see below).
- `features`: `_CLIENT_FEATURES`,
  with `sharedPlaylists` and `readiness` on,
  which shared playlists and the ready state need,
  `featureList` on,
  `persistentRooms` on,
  and `chat`, `managedRooms` and `setOthersReadiness` off;
  `uiMode` is `"konkikai"`.
  The server only uses `persistentRooms` to decide
  whether to prepend its persistent-rooms notice to the MOTD;
  it persists rooms regardless,
  and its `List` adds empty persistent rooms for GUI clients only,
  which konkikai is not, as its `uiMode` is `konkikai`.

After the Hello it requests the user `List`.
The server's Hello saves the server and room as the first recent room
through the connection's `on_joined` callback (`_remember_join` in `konkikai/__init__.py`),
unless the room is the fallback `default` of an unset `syncplay.room`.
The features of the server's Hello are kept in `server_features`
(read them with `server_feature(name, default)`),
merged with later `Set.features` messages
and cleared on teardown, like the MOTD.
The MOTD of the server's Hello is kept in `motd`
and shown in the host UI's room panel (`local-room-panel.tsx`).
Incoming chat messages only go to the room log;
konkikai cannot send any.

Syncplay has no rename message:
`rename()` rejoins the current room with a new Hello
when the configured name changed (`POST /api/syncplay_name`, the Syncplay import).
`switch_room()` tears the connection down and starts again;
an empty room disconnects and stays offline.

### The compat version

`SYNCPLAY_COMPAT_VERSION` (`"1.7.6"`) is the official client release
whose protocol konkikai was last reviewed against.
Servers compare `realversion` with their own threshold
and announce in the MOTD that the client is outdated once they move past it.
The constant is bumped only after reviewing the upstream changes since that release,
never just to silence the MOTD.
The project skill [`syncplay-upstream-check`](../../.claude/skills/syncplay-upstream-check/SKILL.md)
does that review and bumps the constant when nothing blocks it.

## Reconnects

- The socket has a read timeout of `_RECV_TIMEOUT_S` (1 s),
  so the receive loop never blocks for long, and TCP keepalive on.
- The server sends `State` every second.
  After `_SERVER_SILENCE_S` (12.5 s) without any data,
  as after a system suspend,
  `JsonProtocolConnection.recv` raises and the client reconnects,
  even if the server's FIN or RST never arrived.
  On Linux the silence is measured with `CLOCK_BOOTTIME` (`_clock`),
  which keeps counting during a suspend.
- A failed connection is retried after `_reconnect_delay(attempt)`:
  `_RECONNECT_MIN_S` (1 s) doubled per attempt, capped at `_RECONNECT_MAX_S` (30 s),
  so 1, 2, 4, 8, 16, then 30 s.
- Losing an established connection is logged and shown on the mpv OSD once
  ("Lost the connection to the Syncplay server, reconnecting",
  `_note_connection_lost`);
  the next successful Hello shows "Reconnected to room ...".
- A teardown clears the users, MOTD, playlist and current item,
  which the new connection receives again from the server.

## Joining and the join gate

A joining client must not pull the room to its own position,
for example to 0:00 of a freshly opened file.

- When the room selects an item while this client has none (a join),
  `_set_current_from_playlist` sets `_awaiting_room_head`,
  and the load waits until a `State` brings the room's playhead
  (`_ingest_room_playstate` then requests it).
- The file is opened paused at the room head
  (`_room_head_now`, the last head advanced by the time since its ping while the room plays).
  The room head itself is the server's position
  plus the estimated one-way delay while playing (`_room_head`).
  The delay is an exponential moving average, 0.7 old and 0.3 new,
  of half the server's `serverRtt`, capped at 1 s,
  ignoring round trips over 5 s (literals in `_update_fwd_delay`).
- `_seek_to_room_locked` then pauses mpv,
  seeks when it is more than 0.5 s off,
  and restores the room's pause state.
  It counts as done (`_join_synced`) when mpv lands within 3 s of the target.
  A room head past the end of the file targets the file's end,
  where mpv clamps the seek,
  so that the seek is not retried on every `State`.
  Until then, ping replies echo the room's own head and pause state,
  and never carry `doSeek`.
- `_can_send_modifications` keeps local pauses and seeks from reaching the room
  until the first room `State` was seen,
  the join seek is done,
  and mpv is within 2 s of the room head
  (a literal in `_can_send_modifications`; "mpv aligned with room head" in the log).
  While mpv is not aligned, the ping path re-requests the seek
  about every third second (`_handle_ping_owned_player`).
- Reports of a local seek are suppressed for 3 s after a `loadfile`
  (`_mpv_load_current`) and for 2 s after a seek to the room head (`_seek_to_room_locked`),
  through `_suppress_local_seek_until`,
  so that the jump of opening or seeking is not read as the user's.
- When mpv disconnects (closed or restarted),
  `_on_mpv_event` resets the join state,
  so that whatever mpv reports next is not taken for a local seek.

## Advertising the file and the ready state

`_advertise_file_and_ready` sends `Set.file` with the name, duration and size,
then the ready state.
It advertises only:

- once the room has selected an item (`playlist_index` is set),
  or after a local switch,
  so that it never announces the first entry by mistake right after joining;
- a file that is present locally or a URL;
  a missing file is not advertised
  (logged once as "Not advertising missing file");
  neither are separators and URLs refused for their domain;
- with a real duration from mpv (over 1 s).
  `_mpv_load_current` loads the file on the loader thread
  and a `mpv-load-meta` thread waits up to 5 s for mpv's duration and size,
  then advertises.
  Duration and size are tagged with the path they belong to (`_ps_meta_path`),
  so the previous episode's values are never sent for a new file.

`_syncplay_filename` sends local files by their base name
and network paths and URLs as they are, as the official client does.

The ready state (`_advertise_ready`) is sent with `manuallyInitiated` true.
It stays not ready after a Hello
until a ping reply finds mpv playing (`_allow_autoplay_ready`),
whether this client or a peer started playback;
from then on the client reports ready for the rest of the connection.

## Drift correction

The local mpv reports its own position.
Room positions are applied only when another user set the room state
(`setBy` is someone else).
Class attributes of `SyncplayConnection`, used in `_handle_ping_owned_player`:

| Constant | Value | Meaning |
|----------|-------|---------|
| `_OWNED_JUMP_S` | 6.0 s | drift at which mpv seeks to the room head |
| `_OWNED_SLOWDOWN_S` | 2.5 s | ahead by this much: slow down |
| `_OWNED_SPEEDUP_S` | 2.5 s | behind by this much: speed up |
| `_OWNED_RATE_SLOW` | 0.96 | speed while slowing down |
| `_OWNED_RATE_FAST` | 1.04 | speed while speeding up |
| `_OWNED_NUDGE_HITS` | 2 | consecutive pings in the same direction before the speed changes |
| `_MANUAL_RATE_BACKOFF_S` | 120 s | no speed nudges after a manual speed change |

On each ping, while both this client and the room play
and no position lease is open (see below):

- drift of `_OWNED_JUMP_S` or more seeks mpv to the room head
  ("jump due to time difference with ...")
  and resets the speed to 1, unless the nudges are paused (see below);
- drift of `_OWNED_SLOWDOWN_S` or `_OWNED_SPEEDUP_S` or more,
  seen on `_OWNED_NUDGE_HITS` pings in a row,
  sets the speed to `_OWNED_RATE_SLOW` or `_OWNED_RATE_FAST`
  ("slowing down" / "speeding up due to time difference with ...");
- smaller drift resets the speed to 1.

A speed change in mpv that konkikai did not make (`_note_speed_change`)
pauses the nudges for `_MANUAL_RATE_BACKOFF_S`
and says so on the OSD;
during that time only drift beyond `_OWNED_JUMP_S` is corrected, by seeking.

A peer's seek (`doSeek` with a `setBy` other than this client)
is applied right away ("<user> jumped from ... to ..."),
and the speed is reset to 1.
A peer's pause or unpause, or one forced by the server's `ignoringOnTheFly`,
is applied when it differs from mpv's state
and no pause lease blocks it (see below)
("<user> paused at ...", "<user> unpaused").
These messages go to the room log and the mpv OSD (`_log_and_show`).

`ignoringOnTheFly` is handled like the official client
(`_parse_ignoring_on_the_fly`, `_build_state_message`):
a server value is bounced once,
and the client counter is repeated until the server acknowledges it.

## Local intent and leases

A pause or seek made in mpv must reach the room
and must not be undone by a room state that was sent before the room saw it.

- `_detect_local_intent` compares an mpv sample with the last reported state.
  A changed pause state is a local pause;
  a position more than 1.5 s away from the extrapolated last report is a local seek.
  When mpv does not answer a ping's position request in time, there is no sample:
  nothing is compared, and the reply carries the extrapolated playhead.
- `_push_local_change` sends a `State` right away
  on mpv's `pause` property change and `playback-restart` event
  (`_LOCAL_INTENT_TRIGGERS`), as the official client does,
  with `doSeek` for a seek.
- A ping can notice the change before the mpv event is handled.
  Whichever path runs first moves the last reported state,
  so the other one finds no change.
  Both therefore log it (`_log_local_change`), and it is logged once:
  a pause or unpause in the room log only,
  a seek also on the OSD ("<name> seeked from ... to ... (+x s)").
- Each local change opens a lease in `syncplay/local_leases.py` `LocalChangeGate`:
  `PAUSE` with the default TTL from `_DEFAULT_TTL` (2.0 s),
  `POSITION` with 3.0 s for a local seek (`_detect_local_intent`)
  and 5.0 s after opening a file at 0:00 (`_mpv_load_current`).
  `_DEFAULT_TTL` also lists `SPEED` and `PLAYLIST`, which no caller opens at base.
- While a lease is open, passive room updates of its domain are ignored
  (`should_apply_inbound` with `forced=False`).
  Forced updates, a peer's `doSeek` or a server-forced pause, apply and close the lease.
- A lease also closes when the room converges to the expected value
  (within 1.5 s for the position, `note_convergence`)
  or when its TTL expires.

## Playlist operations and markers

The frontend changes the shared playlist with operations
(`POST /api/syncplay_playlist` with `ops`, `apply_playlist_ops`)
instead of sending a full list,
so that concurrent edits of two clients do not overwrite each other:

- `add` (`paths`, optional `at`; paths already in the list are skipped),
- `remove` (`paths`),
- `move_paths` (`paths`, `to` as an index in the list without the moved paths),
- `replace` (`old`, `new`),
- `set` (`files`, a full replacement kept as an escape hatch).

They apply to the client's current copy of the room's list;
the result is normalised,
the current item is kept by path (`_rebind_playlist_index_locked`),
and `playlistChange` and `playlistIndex` are sent to the room.

`normalize_playlist` runs on every outgoing list and every incoming `playlistChange`:

1. `unique_playlist_first_wins` drops later duplicates,
   as the official client's playlist widget does.
2. `close_sections` (`syncplay/playlist_markers.py`) adds a closing marker
   to every section that ends implicitly, at the next marker or the end of the list.
   A separator is a line starting with 10 or more hyphens (`_MARKER_RE`),
   a section starts with `-----[name]-----` and ends with `-----[/name]-----` (`_SECTION_RE`).
3. `name_section_ends` renames closing markers after the section they close,
   since the frontend matches them by position
   and a rename in another client leaves the old name behind.

New closing markers get `_PADDING` (25) hyphens on each side,
and more where needed so that no two markers have the same number of hyphens,
since some Syncplay clients treat such markers as duplicates.
When normalisation changed an incoming list,
konkikai publishes the normalised list back to the room.
The marker syntax from the user's side is in [playlist](../playlist.md).

Incoming changes are logged against the last list the room confirmed
(`_log_playlist_change`, `syncplay/playlist_diff.py` `diff_playlists`):
moves are the entries outside a longest common subsequence,
so a dragged entry is one move.
Changes by other users also go to the OSD.

### Authors of own writes

Own edits and selections are logged when the server echoes them,
but the echo names only the connection's user.
To log the AniList user who made a change in the remote UI
(see [rooms](../rooms.md#messages-on-the-osd-and-in-the-room-log)),
the routes pass `request_actor()` (`anilist/sync.py`) as `actor`
to `apply_playlist_ops`, `update_playlist` and `set_playlist_index`.
The connection keeps it in an `OwnWrites` (`syncplay/own_writes.py`) until the echo arrives,
one for the sent playlists and one for the sent indices:

- Every own write is added, with `None` when there is nobody to name,
  as for the advance at the end of a file and a published normalised list,
  so that its echo cannot pick up the author of another write.
- An echo is our own when it names the user of the server's Hello (`_is_own_name`),
  which differs from the name sent when the server shortened it or it was taken.
- The server echoes the writes of one connection in order,
  so an own echo takes the oldest write with its value and drops all older ones.
  Changes by other users leave the pending writes alone.
- A rejected playlist drops the oldest pending playlist.
  The `playlistIndex` naming the room that comes with it drops nothing,
  since the index sent after the rejected playlist is still echoed under our name.
- The first playlist after a join clears both,
  including writes that failed to send.

### Rejected playlist changes

The server accepts a `playlistChange` only from a user who may control the room
and only for a list within its limits
(`PLAYLIST_MAX_ITEMS`, `PLAYLIST_MAX_CHARACTERS`).
It broadcasts an accepted change to the room with the sender's name as `user`.
A rejected change is answered to the sender only,
with the room's own playlist and `user` set to the room name
(`setPlaylist` in the server's `server.py`).
The server truncates room names to `MAX_ROOM_NAME_LENGTH` (35),
so konkikai compares `user` with the first 35 characters of its room name
(`_is_playlist_rejection`).

konkikai then adopts the room's list as the last one the room confirmed,
logs `PLAYLIST_REJECTED_MESSAGE`,
and publishes a `playlist_rejected` notification
(payload `room` and `message`, 30 minutes TTL, every browser).
It writes no "added", "removed" or "moved" lines and publishes no normalised list.
The reply's `playlistIndex` is processed as usual;
it names the same item, so mpv does not reload.
The notification is published after the connection lock is released,
since the SSE producers take that lock.

Servers do not announce their playlist limits,
so konkikai checks nothing ahead of time.

## Selecting an item

- **Picked in this client** (`set_playlist_index`):
  separators cannot be selected.
  The item opens paused at 0:00 and the next ping reply announces `doSeek`,
  pulling the room to 0:00.
  An item picked in this client opens even on an untrusted domain.
- **Picked by a peer**:
  the item opens at 0:00 without `doSeek`.
  Until the peer's seek or report arrives,
  the server still reports the previous file's position;
  while `_hold_room_pos_at_zero` is set,
  room positions over 2 s are ignored until then,
  unless they come from a peer's seek
  (a literal in `_ingest_room_playstate` and again in `_handle_ping_owned_player`).
- **On join**: see the join gate above.

When the room's `playlistIndex` brings a new file (`_set_current_from_playlist`),
konkikai also starts preparing it in the background
(`media/warmup.py` `prepare_playlist_item` with reason `select`).
Two links are the same file only when their whole URLs are equal,
because many links end alike, such as YouTube's `watch?v=...`;
anything else compares by base name (`_same_item`).

## File matching

The room users panel compares each user's file with this client's,
using Syncplay's own rules in `syncplay/file_match.py`
(`get_room_users` sets `file_matches`, `size_matches` and `duration_matches`):

- names ignore case and the characters in `_STRIP_RE`,
  and the hidden name `HIDDEN_FILENAME` matches anything;
- names and sizes also match their hashed form,
  the first 12 hex digits of the SHA-256 (`_hash`), as sent in Syncplay's privacy modes;
- a size of 0 or an unknown length matches anything;
- lengths match when their rounded values differ by less than
  `_DURATION_THRESHOLD` (2.5 s).

To open an item, `_resolve_media_path` takes URLs and network paths as they are,
an existing absolute path as it is,
and otherwise looks the base name up in the shared media index
(`media/browser.py` `find_basename_path`, see [media internals](media.md)).

## End of file

mpv runs with `--keep-open=yes`, so it stops on the last frame
and reports `eof-reached`.
`_maybe_advance_on_eof` starts `_advance_after_eof` once per end of file,
and only once mpv is aligned with the room.
The advance:

- does nothing within 5 s of a playlist index change
  (a literal in `_advance_after_eof`),
  so that a selection that just happened is not skipped;
- stops at the end of the playlist ("End of playlist"),
  before a separator without selecting it ("End of section (separator)"),
  and before a URL on an untrusted domain,
  as the official client does;
- otherwise selects the next entry,
  opens it paused at 0:00,
  and sends `playlistIndex`;
  the reply announces `doSeek`, so the room waits paused at 0:00 of the next item.

## Trusted domains

`syncplay/trusted_domains.py` mirrors the official client's
`_isURITrustableAndTrusted`.
Only `http` and `https` URLs are ever trusted (`TRUSTABLE_WEB_PROTOCOLS`);
with "only switch to trusted domains" off, all of them are.
Otherwise an entry `domain[/path prefix]` matches the host name
with or without `www.`,
and `*` matches one label of the host name.
`DEFAULT_TRUSTED_DOMAINS` (`youtube.com`, `youtu.be`)
applies while `config.toml` has no list.

When the room switches to an untrusted URL,
`_refuse_untrusted_url` logs it and shows it on the OSD instead of opening it,
and the URL is not advertised.
Saving the trusted domains calls `retry_untrusted_load`,
which opens the refused URL if the new list covers it.
The settings themselves are described in [rooms](../rooms.md)
and [configuration](../configuration.md).

## Missing files

When the current item has no file under the media directories:

- `_mpv_load_current` records it as `_unavailable_item`
  and requests a forced rescan of the media directories
  (`prepare_playlist_item` with reason `load-miss`).
- The first ping reply after that pauses a playing room once
  (`_pause_room_for_unavailable_item`),
  logged as "<name> paused at ...: ... is not available here".
  Without it, the reply would echo the room head and the room would play on without us.
  A peer unpausing afterwards is not overridden.
- `_start_file_wait` logs "... was not found in the media directories"
  and starts a thread that looks for the file
  every `_FILE_WAIT_POLL_S` (2 s) while the item stays current.
  It loads the file once it has `_FILE_WAIT_MIN_BYTES` (32 MiB),
  enough for mpv to read the container headers and the fonts Matroska stores first,
  or, when it is smaller and no `.incomplete` marker of a konkikai download exists,
  once its size has not changed for `_FILE_WAIT_SETTLE_S` (10 s).
  konkikai's own downloads appear in the media index as soon as they have data;
  files copied by other means are found within `library.MISS_REFRESH_S` (30 s, `media/library.py`).

The download side is described in [downloads](../downloads.md).

## Next-item warmup

`_arm_warmup_timer` schedules a warmup of the next entry
`PREPARE_NEXT_S` (25 s, `media/warmup.py`) before the end of the current one,
measured in wall-clock time at the current speed.
It is re-armed on pause, speed, duration, `playback-restart` and `file-loaded`
(`_WARMUP_TRIGGERS`),
not armed while paused,
and re-checked against the real position when the timer fires,
re-arming at least `_WARMUP_REARM_MIN_S` (0.5 s) later if playback lagged.
A warmup that is already due also waits `_WARMUP_REARM_MIN_S`,
so that a burst of mpv events, such as the pause, unpause and restart of a seek,
prepares the next entry once.
`media/warmup.py` `maybe_prepare_next` skips the last entry, separators and URLs.
`prepare_playlist_item` warms the disk cache for a local file,
hinting its first `_WARM_BYTES` (32 MiB) with `posix_fadvise`
and reading its first `_READ_CHUNK` (4 MiB),
or requests a rescan when the file is missing,
and refreshes the AniList lists of the accounts receiving updates.
A call with the same item and reason as the previous call within 10 s is skipped
(a literal in `prepare_playlist_item`).

## Room log

`_log_line` keeps the last 200 lines (`_log_max`) with a timestamp
and also writes them to the backend log.
`GET /api/room/log` returns the last `limit` of them, 100 by default.
The `log` event topic carries only a counter (`log_seq`) that changes with every line,
so that only pages that show the log request the lines:
the "Log" tab reads the last 80 when it is selected and on every `log` event.
All connections share the counter,
so a replaced connection never repeats a value,
which the event hub would drop as unchanged.
`_log_and_show` additionally shows a line on the mpv OSD.

## Sub-playlists

Sub-playlists live in hidden Syncplay rooms next to the main room,
read and written by connections of their own
(`backend/konkikai/subplaylists/`).

### Idle connections

`IdleConnection` (`subplaylists/idle.py`) is a connection
that holds the playlist of one room at a time
and never plays anything.
`start(room)` sends a `Hello` with the user name the manager gives it (`_idle_name`),
the same `version` and `realversion` as the main connection,
and features without readiness.
The name is `<configured name>.knk` for `R_knk` and `<configured name>.knk<id>` for `R_<id>`,
so that each connection of a host has its own name.
The server truncates names to its `maxUsernameLength` feature (16 by default)
before making them unique,
so the configured name is shortened to keep the suffix whole.
The server makes the name unique (`findFreeUsername` in Syncplay's `server.py`)
by appending `_`,
which happens when another konkikai with the same name is in the room,
or when a reconnecting connection's previous name is not gone yet;
the name the server answered with is kept as `user`.

The `subplaylists-idle` thread answers every `State` ping right away
with `paused: true` at position 0,
echoing `latencyCalculation`
and bouncing a server `ignoringOnTheFly` once, like `_build_state_message`.
An idle connection never sends `Set.file`, `Set.ready`
or a `State` with `paused: false`,
so it neither shows a file in the room nor changes its playback.
Apart from pings it handles only `playlistChange`, the user updates and `List`.
A lost socket calls `on_lost`;
there is no reconnect loop, the caller opens a new connection.

A connection stays in the room it joined until it is stopped or lost.
On a join the room's playlist comes before the `Hello` reply (`addWatcher`),
so the first `playlistChange` after `start` is the room's;
it is held back until the `Hello` reply,
so that `user` is known once the room is held.
`room` is `None` while joining,
and `wait_ready(room, timeout)` blocks until `room` is held.

`set_playlist(files)` sends a `playlistChange` for the held room
and adopts `files` at once in `playlist`;
`confirmed` keeps the playlist as the server last sent it.
`on_playlist(room, files, user)` reports every playlist the server sends,
the one of the join included,
never the optimistic adoption.
The server answers a rejected change (`setPlaylist`)
with the room's previous playlist and the room name as `user`;
the connection adopts that list and calls `on_rejected(room)` instead of `on_playlist`.

After the join playlist the connection requests the user `List`;
its answer sets `members` to the names in the held room, the connection's own included,
and `Set.user` join, leave and room-switch updates keep them current;
`on_members` reports each change.
Every callback runs on the `subplaylists-idle` thread,
never on the thread calling `start`, `set_playlist` or `stop`.

### Rooms and the metadata room

The sub-playlists of room `R` live in `R_<id>`,
`<id>` three random digits drawn again while already listed (`metadata.new_id`),
and their names, order and the played rule in `R_knk` (`subplaylists/metadata.py`),
one entry per line:

```
konkikai-subplaylists 1
played 50 25
042 Cozy
917 Isekai backlog
```

The first line is the format;
a non-empty `R_knk` with another first line disables sub-playlists (reason `metadata_foreign`)
and is never written.
`played <position %> <played %>` is optional, defaults 50 and 25;
unknown lines are ignored and dropped on the next write.
Without lists and with the default rule the room is cleared,
so that a persistent server forgets it.
Sub-playlists are disabled (reason `room_name_too_long`)
when `len(R) + 4` exceeds the server's `maxRoomNameLength` (`server_feature`, 35 by default),
as the server would truncate `R_knk` and `R_<id>`.

### The manager

`SubplaylistManager` (`subplaylists/manager.py`, `get_manager()` in the package)
runs `tick()` every `SUPERVISOR_INTERVAL_S` (1 s) on the `subplaylists` thread,
started and stopped by `Backend`.
It waits until the main connection has settled in `R`
(`is_settled`: the room's playlist and state seen,
and the current item opened at the room position),
or has been connected to the same room for `SETTLE_FALLBACK_S` (10 s),
so that its connections do not slow down the join.
Once settled it stays in `R` while the main connection does,
even though an item change makes `is_settled` false for a while.
A change of the main connection's room, server, name or object
closes every connection and starts over;
so does a disconnect.

One idle connection holds `R_knk` for as long as konkikai is in `R`;
a lost one is reopened by the next tick.

With `-v` (see [Command-line flags](../configuration.md#command-line-flags)),
the loggers `konkikai.subplaylists.*` trace the feature:
the room followed and the server's limits,
the metadata read and written, echoes and foreign changes,
idle connections joining, closing and their members,
sub-room writes and changes by others,
and each played move with its delay and outcome.
Log messages quote room names and add the sub-playlist's name, as in `'R_123' ('Backlog')`
(`_describe_room`);
the names of lists deleted since konkikai joined the room are kept for this.
Its members are the konkikai instances in the room (`konkikai_members`, sorted case-insensitively),
and `own_rank` is the index of the connection's own name among them.
Metadata writes are read-modify-write against the manager's latest lines,
which include own writes whose echo has not arrived yet,
so that the echo of an earlier write does not undo a later one;
they are forgotten when the metadata connection is lost.

Every listed sub-room has a connection of its own while the state is `ready`,
on servers with and without persistent rooms alike:

- The tick opens the connection of every listed sub-room that has none,
  so a list another konkikai created is joined by the next tick,
  and a lost connection is reopened.
- The tick closes the connection of a list that is no longer listed,
  unless an action holds it (`restore` below).
  A lost metadata connection closes none of them.
- An action that needs a list uses its connection
  and waits up to `LOAD_TIMEOUT_S` (5 s) for the room's playlist only while the room connects.
  A timeout or a dropped connection answers `503 subplaylist_unavailable`,
  a failed metadata write `409 unavailable` and leaves the metadata as it was.

The snapshot (`GET /api/subplaylists`, topic `subplaylists`)
carries the state, the lists, the played rule,
the contents of every list a connection holds, with their `displays`,
and as `loading` the listed lists whose contents are not held yet.

### Actions and the room log

`POST /api/subplaylists` takes an `action`:
`create`, `rename`, `reorder`, `delete`, `restore`, `clear_played`
and the host-only `played_rule`.
They answer `409 unavailable` unless the state is `ready`.
`delete` removes the list's metadata line, then clears the room's playlist,
closes the connection and answers the name, index and former playlist;
a failed metadata write leaves the contents in place.
`restore` puts them back, contents first,
and holds the sub-room until the metadata line is written,
so that its connection is not closed as unlisted
and a server without persistent rooms cannot drop the room in between.
Read-modify-writes of a sub-room hold a lock per room.

The actions log `Created sub-playlist '<name>'`, `Renamed sub-playlist '<old>' to '<new>'`,
`Deleted sub-playlist '<name>'`, `Restored sub-playlist '<name>'`
and `Cleared the played section of '<name>'` through `add_log_line`.
With an `actor`, which the route passes
(`request_actor()`, or `own_name()` of the manager for the host UI),
the line starts with it, as in `aki (AniList) created sub-playlist '<name>'`.
Changes seen in a connected sub-room are diffed against the previous playlist
the server sent on the same connection, like `_log_playlist_change`,
and logged as `<editor> added '<file>' to '<name>'` (`removed ... from`, `moved ... in`,
or `<n> items`), the editor's name without `.knk`, a list id and trailing `_`;
own writes are logged this way too, when their echo arrives,
with their `actor` as the editor if they have one (see [Editing sub-playlists](#editing-sub-playlists)).
The first playlist after a join is not logged.
A rejected change logs `The server rejected the change of sub-playlist '<name>', probably because the playlist is too long`
and publishes it as a `playlist_rejected` notification.
Edits made while konkikai is not in the room are not seen.

### Editing sub-playlists

Every op of `POST /api/syncplay_playlist` may carry `list`:
`main` (the default) or a sub-playlist id.
A body without any `list` and without the ops below
goes to the main connection's `apply_playlist_ops` exactly as before.
Otherwise the ops are applied in order,
consecutive ops of one list as one write:
the main playlist's through `apply_playlist_ops`,
a sub-playlist's through `SubplaylistManager.apply_list_ops`,
which applies them with `playlist_ops.apply_ops` to the room's latest playlist,
normalizes the result and writes it when it changed.
Four ops work across lists:

- `send_back` (on `main`, with `to` and `paths`)
  removes the paths from the main playlist
  and appends to `to` every path whose entry `to` lacks (`entries.append_missing`).
- `move_to` (on a sub-playlist, with `to` and `paths`)
  removes the paths from that list and appends the missing ones to `to`;
  a move to the same list does nothing.
- `copy_to` (on any list, with `to` and `paths`)
  appends the missing ones to `to` and leaves the list it is sent for alone.
- `remove_everywhere` (on `main`, with `paths`)
  removes the exact paths from the main playlist
  and every entry with the same entry key from every sub-playlist,
  the played section included.
  The sub-playlists are visited one after another through the sub-room connections (`_visit`);
  one whose room cannot be loaded is skipped.

Markers among the paths are appended too, so a section moves or copies as a whole;
one whose hyphen count `to` already has gets hyphens added (`unique_marker`).
`send_back` on a sub-playlist, `remove_everywhere` on a sub-playlist
or `move_to` on `main` answer `400 invalid_op`;
an unknown list answers `404 unknown_list`,
sub-playlists that are not ready, or not yet following a replaced main connection
(`require_main`, until the next tick), `409 unavailable`
and a room that cannot be loaded in time `503 subplaylist_unavailable`.
The answer carries the main `playlist`,
the new contents of every sub-playlist the request wrote as `lists`,
and for `remove_everywhere` the `removed` entries as `{list, index, path}`,
indices before the removal and ascending per list.
The frontend undoes `remove_everywhere` with ordinary `add` ops
carrying each removal's `list` and `index` as `at`.

Cross-list writes are not atomic.
`send_back` and `move_to` load every sub-playlist they write before writing any,
so an unknown or unavailable list changes nothing;
the main playlist is written first, then the sub-playlists.
Own writes are logged like any other edit when their echo arrives,
under the AniList user who made them, or else under the main connection's name.
As for the main playlist (see [Authors of own writes](#authors-of-own-writes)),
an `OwnWrites` per sub-room connection (`_Pooled.authors`) keeps the `actor` of every write,
quiet ones included, until its echo arrives.
Only a playlist naming the connection's own user takes from it,
so an identical change by someone else is logged under their name.
A rejection drops the oldest write.

A read-modify-write of a sub-room starts from the latest own write
whose echo has not arrived yet, like the metadata writes,
since the echo of an older write sets the connection's playlist back;
a playlist from someone else or a rejection drops the pending writes,
but not the authors of those whose echo still follows.
The echo of a quiet write (`_Pooled.quiet`, used by the played move below) logs no diff.

### The played move

An entry of the main playlist moves into the played section of the sub-playlists
once the room has played it.
This applies to any played item whose entry key matches a sub-playlist row,
whether it was pulled from that sub-playlist or added to the main playlist otherwise.
The played rule is shared by the room:
the `played <p> <q>` line of `R_knk` (`SubplaylistManager.played_rule`, defaults 50 and 25),
independent of the AniList settings.

`PlayedTracker` (`subplaylists/played.py`) ticks every 2 s on the `subplaylists-played-tracker` thread,
started and stopped by `Backend` with the manager,
whether or not anyone is logged in to AniList.
It follows the main connection's current item
and accumulates the time this host's mpv really played it,
with `PlayedTime` and `threshold_met` from `playback_progress.py`
like the AniList tracker:
only while mpv plays and its path has the item's base name (`entry_key`),
never for a marker line.
Once the position and the played time reach their shares of the length,
the item is marked as met;
a change of the current item to another item then calls `mark_played` with the item played.
A changed current item resets the evaluation,
and a change of server or room, or a disconnect, forgets the item without a move.

Every konkikai whose own mpv met the rule performs the move,
in turns, so that they do not write a sub-room at the same time
(a read-modify-write from a stale playlist could drop an edit made in between):

- The instances are ranked by the members of `R_knk`,
  which are exactly the konkikai instances in the room,
  sorted case-insensitively (`konkikai_members`);
  `own_rank` is the index of the metadata connection's own server-assigned name.
  With `isolateRooms` the user list holds the own room only, which is `R_knk` itself.
- `mark_played` counts the listed sub-playlists holding the entry outside their played section
  in this host's held contents (`_holders`);
  a list whose contents are not held yet counts as holding it.
  When none holds it, no turn starts: nothing waits and nothing is written.
- Otherwise it waits `own_rank() * played_slot_s(n)` on a `subplaylists-played` thread,
  `n` being that count when the item changed,
  with `played_slot_s(n) = PLAYED_SLOT_BASE_S + PLAYED_SLOT_PER_LIST_S * n` (4 s, 1 s per list holding it).
  The base covers the 2 s tick of the tracker as skew between the hosts
  and the echo of the previous turn's writes.
  Hosts see the same rooms, so their counts usually agree.
  When they differ, a turn shifts by the rank times the difference,
  a second per differing list and rank,
  which eats into the base's margin.
  A late turn costs nothing, as the move is idempotent and the turn finds the work done.
  An early turn may overlap the previous one,
  and two passes editing the same sub-room at once can drop an edit made in between,
  which the base's margin makes unlikely.
  The wait ends early when the manager leaves the room, and then nothing is written.
  The pass writes only the sub-rooms of the room it waited for (`_visit` and `_editing` with `expected`):
  a room change before or during the pass ends it.
- It then visits every sub-room through the sub-room connections (`_visit`)
  and moves the entry wherever it is found outside the played section
  (`entries.move_to_played`, normalized).
  An entry already in the played section is left alone,
  so a later turn finds the work done and writes nothing;
  a host that did not meet the rule never acts,
  and one that leaves mid-pass leaves the remaining rooms to the next turn.
  Moves are serialized by one lock.

The played section is the first section whose start marker is named exactly `played`;
when none exists, one is created at the top of the sub-playlist,
and moved entries go to its end.
Each sub-playlist changed logs `Moved '<file>' to the played section of '<name>'`.
These writes are quiet: besides `pending`, the connection's entry keeps them in `_Pooled.quiet`,
and the echo of a quiet write logs no diff of its own,
which would only list the markers and the moved entry.
