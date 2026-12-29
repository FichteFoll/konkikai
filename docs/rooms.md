# Rooms and sync

konkikai is a Syncplay client.
It joins a room on a Syncplay server like the official client does,
shares the room's playlist and playhead with everyone in it,
and plays the room's current item in mpv on the host.
Other room members can use the official Syncplay client
or another konkikai.

This page describes rooms and syncing from the user's side.
The exact thresholds and timings are listed in [Syncplay internals](internals/syncplay.md).

## Servers and rooms

The join control is one field for the server and the room,
a "Join" button
and, while konkikai is in a room, a "Leave" button.
The host UI shows it above the room's users.
Only the host joins and leaves rooms;
the remote UI has no join control
(see [LAN clients](lan-clients.md)).

- The field takes the address `host[:port]/room`,
  for example `syncplay.pl/anime` or `syncplay.pl:8997/anime`.
  Everything after the first `/` is the room.
  Without a port, konkikai uses 8999,
  and it shows addresses on port 8999 without the port.
  Anything else marks the field
  and shows "Expected host[:port]/room" in a notification.
- Focusing the field selects its text
  and opens a dropdown of the recent rooms, newest first.
  It shows all of them until you type,
  then only those whose address contains what you typed.
- Enter joins the address in the field,
  or the highlighted recent room when the arrow keys highlighted one.
  Clicking a recent room joins it at once.
  Escape closes the dropdown and brings back the previous address.
- A room is saved at the top of the recent rooms, together with its server,
  once the server accepts the join.
  A join that fails saves nothing,
  and a saved room stays until you delete it in the settings.
- "Leave" disconnects from the server,
  and konkikai stays offline until you join a room again.
- A notification reports each join or leave and its errors,
  so the row never changes its height.

Joining stores the room and server as the active ones,
so the next start of konkikai joins them again.

> [!NOTE]
> After "Leave", the next start joins the room named `default`,
> as when no room was ever set.

The recent rooms are listed in the host UI under Settings, "Room",
as "Recent rooms", each with a delete button.
The remote UI has no "Room" tab in its settings.
The keys behind them are described in [Configuration](configuration.md).

## Your name

The name others see in the room is the "Username" in the host UI under Settings, "Room".
An empty name becomes `Anonymous`.
Changing the name rejoins the current room under the new name at once,
since Syncplay has no way to rename a user in place;
the room log shows `Rejoining as '<name>'`.

When the server rejects the name, for example because it is taken,
konkikai tries once more with `_` appended.

## Joining a room

On joining, konkikai waits for the room's position before it opens the current item.
It then opens the file paused at the room's position
and pauses or plays along with the room.
Until mpv has arrived at the room's position,
konkikai keeps reporting the room's position,
so that a slowly opening file never pulls the room back to its start.

konkikai announces the current file to the room
only when the file exists on the host and mpv knows its length,
so the room never sees a file konkikai cannot play.
See [Missing files](#missing-files) for what happens otherwise.

## Readiness

Syncplay lets each user report whether they are ready to watch.
konkikai reports "not ready" after joining
and "ready" once playback has run in mpv,
whether you pressed play or the room started playing.
This starts over on every join and reconnect.

## How playback stays in sync

mpv on the host is the player konkikai reports to the room.
Every pause, unpause and seek made in mpv,
in the host UI or in any remote UI
is sent to the room,
and every pause, unpause and seek of another room member is applied to mpv.

While everyone is playing,
the server reports the room's position about once per second,
and konkikai compares mpv's position with it:

- A small difference is corrected gradually:
  mpv plays slightly slower when it is ahead
  or slightly faster when it is behind,
  until it is back in step, then returns to normal speed.
- A large difference is corrected by seeking mpv to the room's position.
- When you change the playback speed in mpv yourself,
  konkikai stops correcting by speed for two minutes
  and only seeks when the difference grows large.
  After that, speed corrections resume,
  which also returns playback to normal speed.

## Messages on the OSD and in the room log

konkikai shows what happens in the room on mpv's on-screen display (OSD)
and writes it to the room log, each line with the time.
`<name>` stands for a room member, `<file>` for a playlist entry.

Shown on the OSD and written to the log:

- "`<name>` paused at `<time>`" and "`<name>` unpaused":
  another room member paused or unpaused.
  Your own pauses are only logged.
- "`<name>` seeked from `<time>` to `<time>`":
  you seeked, in mpv or in a konkikai UI.
  It is shown so that everyone watching the host's screen can follow and undo it.
- "`<name>` jumped from `<time>` to `<time>`":
  another room member seeked, and mpv followed.
- "jump due to time difference with `<name>`":
  mpv was too far from the room's position and was seeked to it.
- "slowing down due to time difference with `<name>`"
  and "speeding up due to time difference with `<name>`":
  a small difference is being corrected by speed.
- "speed set to `<speed>`x manually, pausing speed corrections for 120s":
  see [How playback stays in sync](#how-playback-stays-in-sync).
- "`<name>` added ...", "`<name>` removed ..." and "`<name>` moved ...":
  another room member changed the playlist.
- "Lost the connection to the Syncplay server, reconnecting":
  see [Reconnects](#reconnects).
- "Server error: ...": the server reported an error.
- "`<file>` was not found in the media directories"
  and "... is not available here": see [Missing files](#missing-files).
- "Not opening `<file>`: `<domain>` is not a trusted domain":
  see [URLs and trusted domains](#urls-and-trusted-domains).
- "End of playlist", "End of section (separator)"
  and "Not advancing to `<file>`: untrusted domain":
  playback stopped at the end of a file instead of opening the next item,
  as described in [Playlist](playlist.md).

Shown on the OSD only:

- "`<name>` joined the room" and "`<name>` left the room".
  The log writes "`<name>` is in the room" and "`<name>` left" instead.
- "Reconnected to room `<room>`".
  The log writes "Connected to `<server>/<room>` as `<name>`" instead,
  as on every connection.

Written to the log only,
among others:
the connection ("Connected to ...", "Successfully connected to server"),
who is in the room and who left,
"playlist loaded",
"The server rejected the playlist change, probably because the playlist is too long"
(which also comes as a notification),
the lines about sub-playlists, listed below,
who changed the playlist selection,
"Seeking to room position ..." after joining or a file change,
your own pauses and playlist changes,
and AniList progress updates (see [AniList](anilist.md)).
The lines about sub-playlists
(see [Sub-playlists and hidden rooms](#sub-playlists-and-hidden-rooms)),
where `<name>` is a sub-playlist:

- `Created sub-playlist '<name>'`,
  `Renamed sub-playlist '<old>' to '<new>'`,
  `Deleted sub-playlist '<name>'`,
  `Restored sub-playlist '<name>'` (after "Undo")
  and `Cleared the played section of '<name>'`.
  With an AniList login they start with the user,
  for example `aki (AniList) created sub-playlist '<name>'`.
- `<editor> added ... to '<name>'`, `<editor> removed ... from '<name>'`
  and `<editor> moved ... in '<name>'`,
  with the file name or the number of items, for example `<editor> added 3 items to '<name>'`.
  Only edits made while konkikai is in the room are seen.
- `Moved '<file>' to the played section of '<name>'`.
- `The server rejected the change of sub-playlist '<name>', probably because the playlist is too long`,
  which also comes as a notification.

They are never shown on the OSD.

Several people can change the playlist through one konkikai,
which is a single member of the room.
When a browser that uses the remote UI makes a change and is logged in to AniList,
the log names that AniList user, followed by "(AniList)",
for example `aki (AniList) added 'x.mkv' to the playlist`.
A room member who is also called aki stays plain `aki`.

- This applies to adding, removing and moving entries
  of the room's playlist and of sub-playlists,
  to selecting another item,
  and to creating, renaming, deleting and restoring a sub-playlist
  and clearing its played section,
  whether or not the account gets progress updates.
- Changes made in the host UI always name konkikai's own name in the room,
  whichever AniList account it is logged in to.
- In a remote browser without an AniList login, the lines name konkikai's own name as well,
  except those about creating, renaming, deleting, restoring and clearing, which name nobody.
- Changes that nobody requested, such as advancing at the end of a file,
  and all pauses and seeks name konkikai's own name.
  Moves to the played section name nobody.
- Only this konkikai's log names AniList users.
  Other room members see konkikai's name in the room,
  as Syncplay transmits no other.

konkikai cannot send chat messages,
but chat the server relays appears in the log
with the sender's name in angle brackets,
for example `<aki> hello` for the message "hello" from a member named aki.

## The room in the host UI and the remote UI

The host UI shows
(see [Interface](interface.md) for where these sit in its layouts):

- the join control and the LAN button (see [LAN clients](lan-clients.md)),
- the server's message of the day (see below),
- the playing item, as the playlist names it, with its episode title
  when the file name carries one,
  and below it your file with its length and size,
- the room card, "Users in room" with the number of members
  (the room itself is in the join control above it):
  - each member as a chip with their name and whether they are playing or paused,
    with "(you)" after your own name,
  - a length or size that differs from your own copy of the same file
    as an amber note on that member's chip,
  - a member whose file differs from the room's current item
    as a red chip, with their file, its length and size listed below the chips,
    once that has lasted 1.5 seconds,
    so that not everyone turns red for a moment when the current item changes,
  - a footer with "Last paused by", naming who paused, at which position and when,
    and one line about the latest sync message from the server:
    the room's position and the member it was taken from,
    your position, the difference between them and the round trip time.
    The line turns amber and shows how long ago that message arrived
    when the last one is 10 or more seconds old,
    which means the connection has stalled,
- the "Log" tab of the info panel: the latest 80 lines of the room log,
  which keeps the last 200 lines while konkikai runs.
  A line too long for the panel wraps below its message, past the time.

The remote UI shows the same room card in the "Room" tab of the info panel
(see [Playback](playback.md)),
with the room address in its head.
Its "Log" tab shows the same lines of the room log as the host UI's.
Neither card repeats your own file, which now playing shows,
but both list the members whose file differs below the chips.
It also shows a toast whenever the host joins another room or server or leaves the room.
The message of the day is only shown in the host UI.

## Sub-playlists and hidden rooms

Sub-playlists (see [Sub-playlists](playlist.md#sub-playlists))
are kept on the Syncplay server in hidden rooms,
so they work with any Syncplay 1.7.6 server and alongside the official client.

- `<room>_knk` holds the names and order of the sub-playlists
  and the shared played rule.
- `<room>_<id>` holds one sub-playlist, `<id>` being three digits.

konkikai joins `<room>_knk` as a member named `<name>.knk`
and `<room>_<id>` as `<name>.knk<id>`.
`<name>` is shortened when needed to fit the server's limit for user names,
16 characters on a default server.
The server adds `_` while such a name is taken,
for example by another konkikai with the same name.
konkikai never shows these members.
Users of the official Syncplay client may see them
in their user list and message pane under the hidden rooms,
and when they join or leave.
Official clients never join the hidden rooms
and see nothing of the sub-playlists in the room itself.

konkikai stays in `<room>_knk` and in the hidden room of every sub-playlist
as long as it is in the room.

- **Room name limit**:
  the two suffixes take up to 4 characters,
  so sub-playlists are disabled when the room name is longer
  than the server's limit for room names minus 4,
  which is 31 characters on a default server.
  The "+" button then explains this in its tooltip.
- **Servers without persistent rooms**:
  such a server deletes a room once nobody is in it,
  and with it the sub-playlists.
  The tab row shows a warning icon:
  "Sub-playlists are lost once no konkikai is in the room: this server does not keep rooms".

## Reconnects

When the connection to the server drops,
or the server stays silent for longer than Syncplay's own timeout,
as after a system suspend,
konkikai shows "Lost the connection to the Syncplay server, reconnecting"
and keeps trying to reconnect,
waiting a little longer after each failed attempt, at most 30 seconds.
Once back, it shows "Reconnected to room `<room>`"
and rejoins as described in [Joining a room](#joining-a-room).

## Message of the day and the "outdated" notice

A server may send a message of the day when konkikai joins.
The host UI shows it under the join control
until you dismiss it in that browser;
a different message shows again.

konkikai tells the server which Syncplay release it is compatible with,
the release whose protocol it was last checked against.
Servers that expect newer clients may say in their message of the day
that your client is outdated.
This is not a setting:
the reported release changes only when konkikai is checked against a newer Syncplay release,
see [Syncplay internals](internals/syncplay.md).
Servers with persistent rooms do not prepend their persistent-rooms notice for konkikai,
as for the official client.

## Missing files

The playlist holds file names, not paths.
konkikai looks each name up in the media directories on the host
(see [Configuration](configuration.md)).
When the room's current item is not there,
for example because it is still being downloaded:

- konkikai shows "`<file>` was not found in the media directories"
  and does not announce a file to the room.
- If the room is playing, konkikai pauses the room once,
  with "... paused at `<time>`: `<file>` is not available here",
  so that the others do not play on without you.
  If someone unpauses afterwards, konkikai does not pause again.
- konkikai keeps looking for the file every few seconds
  and opens it, at the room's position, once enough of it is there:
  as soon as it holds enough data for mpv to start,
  or, for a smaller file that is not one of konkikai's own partial downloads,
  once its size has stopped changing for a few seconds.
  The log then shows "`<file>` is available now, opening it".
- konkikai stops waiting when the room moves on to another item.

Downloads by konkikai are found as soon as they have data,
files that appear by other means within half a minute.
See [Downloads](downloads.md) for fetching missing episodes over SFTP,
and [Playlist](playlist.md) for the Missing and Partial badges.

## URLs and trusted domains

Playlist entries may also be URLs, which mpv streams.
Like the official Syncplay client,
konkikai opens a URL on its own, when the room switches to it,
only if its domain is trusted.
A URL is never trusted unless it is `http` or `https`.

- "Only switch to trusted domains" (host UI, Settings, "Room") is on by default.
  Turned off, every `http` and `https` URL is opened.
- "Trusted domains" lists the trusted domains, one per line, as in Syncplay.
  The default is `youtube.com` and `youtu.be`.
  A `www.` prefix is implied,
  `*` stands for one subdomain level, as in `*.example.org`,
  and `domain/path` trusts only URLs under that path.
- The row menu of a URL on an untrusted domain offers "Trust `<domain>`"
  in the host UI, which adds the domain to the list.
- When the room switches to a URL on an untrusted domain,
  konkikai does not open it and shows
  "Not opening `<file>`: `<domain>` is not a trusted domain".
  Picking that entry in the playlist yourself opens it anyway,
  and so does trusting its domain while it is the current item.
- At the end of a file, konkikai does not advance to a URL on an untrusted domain.

konkikai also asks the servers on the trusted domains for the file names of links in the playlist,
regardless of "Only switch to trusted domains"
(see [Direct links](file-names.md#direct-links)).

## Importing from Syncplay

konkikai can copy the current server and room, the name and trusted domains,
and more, from the official client's settings.
See [Configuration](configuration.md) for the first-run prompt,
"Import from Syncplay" under Settings, "Room",
and what exactly is imported.
