# The interface

konkikai serves one web UI in two variants,
depending on where the browser that opens it runs.

- The **host UI** is what a browser on the computer running konkikai sees,
  through the loopback address (`http://127.0.0.1:5000` by default).
  mpv plays on that computer,
  so the host UI manages the room, the playlist and the settings,
  but has no playback controls of its own.
- The **remote UI** is what phones, tablets and laptops on the local network see,
  through the LAN listener on port 8080.
  It adds a now-playing view with the transport, the seek bar and the volume,
  so the device works as a remote control for mpv on the host.
  See [LAN clients](lan-clients.md) for starting the listener,
  the certificate, and what LAN clients may change.

Each screenshot below shows the light theme in its top-left half
and the dark theme in its bottom-right half, split along the diagonal.

## Host UI

<img src="images/host.webp" alt="The host UI: room panel and info panel on the left, playlist on the right" width="720">

On wide windows the host UI has two columns.
The left column holds, from top to bottom:

- a note that playback is controlled in mpv,
- the room join control and the "LAN off" / "LAN on" button
  that starts and stops the LAN listener,
  with the address of the remote UI below them while it runs
  (see [Rooms](rooms.md) and [LAN clients](lan-clients.md)),
- the server's message of the day,
  which can be dismissed and comes back when the server sends a different one,
- the playing item with its series title, episode, episode title and file,
- the room card, "Users in room", with the users as chips with their play state,
  the files that differ, who paused last and the sync line
  (see [Rooms](rooms.md#the-room-in-the-host-ui-and-the-remote-ui)),
- the info panel, which fills the rest of the column
  and shows the room's "Log" by default
  (see [Info panel](playback.md#info-panel)).

The playlist fills the right column (see [Playlist](playlist.md)).
Once the room has sub-playlists,
a tab row sits above the playlist header
(see [Sub-playlists](playlist.md#sub-playlists)).

Below 768 px width, everything is stacked in one column:
the room panel, then the playlist, then the info panel.

Play, pause and seek in mpv's own window,
or with the [keyboard shortcuts](playback.md#keyboard-shortcuts),
which work in the host UI as well.

## Remote UI

Its browser tab is titled "konkikai remote",
so it can be told apart from the host UI's "konkikai".

The remote UI switches between two layouts at a page width of 768 px.

### Wide layout

<img src="images/remote-wide.webp" alt="The wide remote UI: now playing on the left, playlist on the right" width="720">

From 768 px on, the now-playing view fills the left column
and the playlist the right one,
with the tab row of the sub-playlists above its header.
When the now-playing column is taller than the window,
it scrolls as a whole, controls included.
The info panel sits below the controls and has no "Up next" tab,
since the playlist is next to it.
See [Playback](playback.md) for the now-playing view.

### Narrow layout

<img src="images/remote-phone.webp" alt="The narrow remote UI on a phone: now playing, info panel and controls" width="260">

Below 768 px, as on phones, the now-playing view is one page that scrolls as a whole:
the thumbnail, the title, the info panel,
and the controls pinned to the bottom of the screen within thumb reach.

The playlist is a full-screen sheet.
The button at the end of the volume row, showing the number of playlist items, opens it.
While the room has sub-playlists, it shows their number as well, after a layers icon.
The sheet closes by:

- the chevron button in its header ("Close playlist"),
- swiping its header down or tapping the handle at its top,
- Escape,
- the browser's back button or back gesture.

The filter shortcut, Ctrl+F or Cmd+F, opens the sheet as well.
The tab row of the sub-playlists sits in the sheet's header
(see [Sub-playlists](playlist.md#sub-playlists)).

## Header

Both variants share the header with the konkikai wheel and title and up to three buttons:

- the AniList menu, for logging in and switching progress updates for your account
  (see [AniList](anilist.md)),
- the downloads button, shown only when an SFTP host is set in Settings, Library;
  its ring shows the progress of the download queue (see [Downloads](downloads.md)),
- Settings, which opens the settings sheet.

## Connection overlay

When the backend cannot be reached,
a dark overlay covers the page and blocks all input,
with a spinner and a message on a panel in its center:

- "Reconnecting to backend..." appears after three failed status requests in a row,
  for example while the network is down.
- "konkikai has stopped" appears when konkikai announced its shutdown,
  for example because mpv was closed on the host.

The page keeps trying and removes the overlay by itself once konkikai answers again.

## Importing from Syncplay on first start

When the host UI opens while a Syncplay `syncplay.ini` exists and konkikai has no `config.toml` yet,
it asks "Import Syncplay settings?".
Declining is not remembered:
the question returns whenever the host UI is opened again, until `config.toml` exists.
The same import is available later under Settings, Room, "Import from Syncplay".
See [Configuration](configuration.md) for what the import takes over.

## Settings

The settings sheet slides up from the bottom.
Like the add sheet and the playlist help,
it closes by dragging its handle or title down,
by a click or tap on the handle or outside the sheet, or with Escape.

Its tabs group the settings by whom they affect;
each tab names that scope at its top.

- **This device** (both variants), stored in this browser only:
  theme (System, Light, Dark), seek step, swipe actions for playlist rows,
  lock-screen or system media controls, keep screen on (remote UI only),
  and system notifications for AniList updates, failed downloads
  and playlist changes the server rejected.
  See [Playback](playback.md), [Playlist](playlist.md) and [AniList](anilist.md).
- **Room** (host UI only), shared by everyone using this konkikai:
  the username, the recent rooms,
  trusted domains and "Import from Syncplay".
  While the room has sub-playlists, the "Sub-playlists" group sets
  the rule for when an entry counts as played
  (two percentages, whole numbers from 1 to 100, empty for the default),
  and says "Applies to room `<room>` and every konkikai in it".
  See [Rooms](rooms.md) and [Sub-playlists](playlist.md#the-played-section).
- **Library** (host UI only), settings of the host computer:
  media directories, series titles, file name rules,
  the lookup of link titles and the hosts it applies to,
  the search script and SFTP downloads.
  See [Configuration](configuration.md), [File names](file-names.md)
  and [Downloads](downloads.md).
- **Playback** (host UI only), settings of the host computer:
  the mpv binary and arguments.
  See [Configuration](configuration.md#mpv).
- **AniList** (both variants):
  your account, which is logged in per browser,
  the title language, the progress rule, which applies to everyone,
  and, in the host UI only, "Update AniList from playback"
  and the "Accounts" logged in on this konkikai.
  See [AniList](anilist.md).
- **Audio output** (both variants), the host computer's playback devices:
  pick the default device and set each device's volume.
  This uses `pactl` and is only available on Linux;
  the tab is hidden when konkikai runs on Windows.
