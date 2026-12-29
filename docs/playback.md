# Playback

mpv plays on the host computer.
The remote UI controls it through the now-playing view;
the host UI has no now-playing view,
since mpv's own window is right there,
but the [keyboard shortcuts](#keyboard-shortcuts) work in both.
See [The interface](interface.md) for where the view sits in each layout.

Every action here goes to mpv on the host,
and from there to the Syncplay room like any other pause or seek:
pausing on a phone pauses the whole room.
See [Rooms](rooms.md) for how the room follows.

## Now playing

From top to bottom:

- **Thumbnail**: a frame of the current video, extracted on the host,
  the site's own thumbnail for links whose titles are looked up
  (see [`media.resolve_link_titles`](configuration.md#media)),
  or a placeholder with the title's first letter when there is none.
  It has a coloured ring while playing.
- **Title**: the series title in your AniList title language, as in the playlist,
  followed by the episode number,
  coloured as in the [playlist](playlist.md#anilist-colours).
  It is shortened to three lines;
  tap or click it to show it in full.
  It collapses again when the next item starts.
  A second line shows the full file name of a local file,
  or details such as the domain for a URL.
  The button next to the title opens the current item's menu,
  the same as the row menu in the [playlist](playlist.md).
- **Info panel**, between title and controls on narrow pages,
  below the controls in the wide layout (see [Info panel](#info-panel)).
- **Seek bar**, transport buttons and volume (see below).

### Seek bar

Drag the bar or tap a position to seek.
While dragging, mpv follows along as soon as the movement pauses briefly.
Small ticks on the bar mark where chapters start;
the [Chapters tab](#info-panel) of the info panel lists their names.

The time on the left is the current position.
The time on the right is the length;
tap it to show the remaining time instead, and tap again to switch back.
The choice is stored in the browser.

The bar is disabled while the length of the current file is unknown.

### Transport

From left to right, the buttons are:
previous playlist item, previous chapter, skip back, play or pause,
skip forward, next chapter and next playlist item.

- **Previous playlist item** and **Next playlist item**:
  skip to the neighbouring playable item, skipping separators.
  They wrap around at the start and end of the playlist.
- **Previous chapter** and **Next chapter**:
  disabled when the file has no chapters,
  and at the first or last chapter respectively.
- **Skip back** and **Skip forward** by the seek step, 10 seconds by default.
- **Play** / **Pause**, in the middle.
  On narrow pages it is larger than the other buttons,
  and the seek times sit above the smaller buttons beside it.

All but the chapter buttons are disabled while there is no current item.

### Volume

The speaker button mutes and unmutes mpv;
its icon follows the volume.
The slider sets mpv's volume from 0 to 100, shown on its right.
Moving the slider while muted unmutes.

This is mpv's own volume.
The host computer's output devices and their volumes are under
Settings, Audio output (see [The interface](interface.md#settings)).

### Seek step

Settings, This device, "Seek step" sets how far the skip buttons,
the Left and Right arrow keys
and the skip actions of the lock-screen controls jump:
5, 10 or 30 seconds.
The default is 10 seconds.
It is stored per browser.

## Info panel

The info panel shows details of the current item in tabs,
in the now-playing view of the remote UI
and below the room panel of the [host UI](interface.md#host-ui),
switched by the tabs at its top
or with the arrow keys once a tab button has focus.
Tabs that have nothing to show are dimmed.

- **Up next** (narrow layout only, the default there):
  the items that will play automatically after the current one, up to ten,
  with a count of any further ones,
  and why playback stops after them:
  at a separator, before or at the end of a section,
  at the end of the playlist, or before a URL on an untrusted domain.
  See [Playlist](playlist.md) for separators and sections.
  Each item shows the show's AniList status as a bar at its left edge
  and its episode number coloured,
  both in the [colours of the playlist](playlist.md#anilist-colours).
  Long titles wrap and URLs show their host and channel
  [as in the playlist](playlist.md#rows) too,
  but the items have no badges.
- **Series** (the default in the wide layout):
  the AniList entry the current item is matched to,
  with its cover, title, format, season and synopsis,
  the episode and airing status, your list progress and score,
  the average score, studio, genres and other titles,
  and a link to the entry on AniList.
  Click your score to change it.
  Without a match it offers "Match manually",
  for a link to a video site only once its title is known.
  See [AniList](anilist.md) for matching and scores.
- **Chapters**: the chapters of the current file with their start times;
  the current one is highlighted, and clicking one seeks there.
- **Room** (remote UI only): the room card with the host's room as `host[:port]/room`, or "Not in a room",
  the users in the Syncplay room as chips with their play state,
  the files that differ,
  and a footer with who paused last and the status line of the latest Syncplay ping,
  see [Rooms](rooms.md#the-room-in-the-host-ui-and-the-remote-ui).
- **Tracks**: the audio and subtitle tracks of the current file as buttons,
  "Off" and one per track,
  with a flag for the track's language where konkikai knows one.
  A file with at least two video tracks also has a "Video" group.
  A group with more than six entries shows a field with the current one
  next to "Off" instead,
  which opens a list of all entries with a filter.
  The up and down arrow keys move through the list and Enter picks the highlighted entry.
  - Links that mpv opens through yt-dlp, such as YouTube,
    and HLS playlists (direct `.m3u8` links)
    also have a "Quality" group without "Off",
    when there are at least two qualities.
    The qualities of links need mpv 0.42 or later.
  - A picked quality applies to the current file only.
  - Switching the quality of an HLS playlist can jump back a few seconds,
    for the whole room.
  - The editions of other files, such as Matroska, are only in mpv's own menu.
    Switching them there can move the position for the whole room.
- **Log** (the default in the host UI):
  the room log,
  pinned to its newest line.
  On narrow pages it fills the space above the controls,
  but takes at least 40% of the screen height, for which the page scrolls if needed.
  See [Rooms](rooms.md#the-room-in-the-host-ui-and-the-remote-ui).

The browser remembers the last tab you picked.
The wide layout has no Up next tab and shows Series instead,
but keeps the choice, so returning to the narrow layout opens Up next again.
The host UI has neither Up next nor Room,
since it shows the playlist and the room users next to the panel.

## Lock-screen and system media controls

Settings, This device, "Lock-screen controls" (remote UI)
or "System media controls" (host UI)
lets the operating system control konkikai like a media player:
from the lock screen and the notification shade of a phone,
or from media keys and desktop widgets, for example over MPRIS on Linux.
It is on by default.

To appear there, the page plays a silent audio loop in the background.
Browsers only start audio after a user interaction,
so while the setting shows "Tap anywhere to start" or "Click anywhere to start",
tap or click anywhere on the page once;
it then shows "Active".
The loop uses some battery.
In Firefox, which needs an almost inaudible tone instead of silence,
it also keeps the screen on while it plays.

What the controls do:

- play and pause,
- previous and next: the previous or next chapter,
  or the previous or next playlist item before the first or after the last chapter,
- skip back and forward by the seek step.

Seeking to a position, for example by dragging the lock screen's progress bar, is ignored:
phones send such seeks with stale positions when they wake up,
which would rewind the room.
Use the seek bar in the page instead.

Turning the setting off ends the media session at once, without a reload.

## Keep screen on

Settings, This device, "Keep screen on" (remote UI only)
keeps a phone's screen from turning off while the page is open and visible.
It needs a secure connection,
which the LAN listener provides with HTTPS (see [LAN clients](lan-clients.md));
the setting is disabled where the browser does not offer it.

## Keyboard shortcuts

All shortcuts work in the host UI and in the remote UI.
The playback keys are ignored while focus is in a text field,
on a button, link or menu item,
or while the backend is unreachable;
holding a key down does not repeat it.

| Key | Action | Where it applies, notes |
|-----|--------|-------|
| Space | Play or pause | Host and remote UI |
| Left / Right | Skip back or forward by the seek step | Host and remote UI |
| Up / Down | Volume up or down by 5 | Host and remote UI |
| N | Next chapter, or the next playlist item after the last chapter | Host and remote UI |
| P | Previous chapter, or the previous playlist item before the first chapter | Host and remote UI |
| M | Mute or unmute | Host and remote UI |
| Delete | Remove the selected playlist rows | Host and remote UI. Only while rows are selected, see [Playlist](playlist.md) |
| Ctrl+F or Cmd+F | Open and focus the playlist filter | Host and remote UI. On narrow pages this opens the playlist sheet as well. Not while a dialog is open, and not while focus is in the room log, where the browser's own find searches the log instead |
| ? | Open the playlist help | Host and remote UI. Not while focus is in a text field or a dialog is open |
| Escape | Close the topmost dialog or sheet, the playlist filter, or cancel a drag in progress | Host and remote UI |
