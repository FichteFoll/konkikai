# Adding media

The "Add" button in the playlist header opens the add sheet.
It has up to four tabs:

- **Browse**: the media directories, and the SFTP server when one is set up.
- **Path / URL**: a file name, path or URL typed or pasted in.
- **AniList Progress**: the next episodes of the shows you are watching.
- **AniList Search**: episodes of one show you search for.

The two AniList tabs appear only while you are logged in to AniList
(see [AniList](anilist.md)).
The sheet opens on the tab you used last, remembered per browser.

Everything you add goes to the room's shared playlist,
where everyone in the room sees it
(see [The playlist](playlist.md)).
Local files are added by file name, as Syncplay expects,
and konkikai finds them in its media directories when they play.
An entry that is already in the playlist is not added twice.

## Browse

Browse lists the folders of the media directories
(Settings, Library, see [Configuration](configuration.md)).

- The chips at the top pick a media directory,
  or "SFTP" for the remote server when SFTP is set up.
- The house button and the breadcrumbs below them move back up the folder tree.
  On SFTP, a refresh button reloads the current folder from the server.
- The search field searches every media directory by file name
  once you type two characters.
  When SFTP is set up, a button below the results switches between
  "SFTP search" and "Local search".
  SFTP search searches the server,
  see [Searching the server](downloads.md#searching-the-server).
  Long result lists are cut off and say so; refine the search to narrow them.

Tap files to select them, or use "Select all" for the files in view.
Long-press a file name to copy it.
Each file also has a menu to look it up
on IMDb, AniDB, MyAnimeList and KeyFrame Staff List
(see [the row menu](playlist.md#the-row-menu)),
and, when an AniList user name is set (see [AniList](anilist.md)),
to add the episode after your AniList progress in its show.

With files selected, the bar at the bottom offers:

- **Add N**: appends them to the playlist.
- **Add & Next** or **Add & Queue**:
  appends them and moves them right after the playing row,
  or, when a marker follows the playing row, to the end of its region.
  For a sub-playlist it is always **Add & Queue**,
  which also queues them in the room's playlist.
  See [Next and Queue](playlist.md#next-and-queue).

Adding files from SFTP also starts their downloads,
unless they are already on disk.
Their rows show as missing or partial until the download has finished,
and a file that is played while it downloads resumes its download.
See [Downloads](downloads.md) for the download queue.

## Path / URL

Type a file name, a full path or a URL and press "Add".
The clipboard button next to it adds the first line of the clipboard in one step;
it appears only where the browser lets konkikai read the clipboard.

A file name is enough for a file in the media directories.
A full path plays as long as the file exists on the machine running konkikai.

URLs are passed to mpv as they are.
Links on the configured hosts, by default sites such as YouTube and Vimeo,
get their titles from yt-dlp,
see [`media.link_title_hosts`](configuration.md#media).
A URL on a domain that is not trusted opens only when someone picks it in konkikai,
not when the room switches to it,
and playback does not advance to it at the end of the previous file.
Trusted domains are described in [Rooms and sync](rooms.md).

## AniList Progress

This tab adds the next episodes of the shows on your AniList watching list
(status Watching),
starting after your progress in each.

- **Episodes per show**: how many episodes to add per show, from 1 to 20.
  It stops at the last episode of a show.
- **Also require these users (watching)**:
  AniList user names whose watching lists must also contain a show.
  Only shows on every list are kept,
  while the episode numbers still follow your own progress.
  The names are remembered per browser.
- **Also search SFTP (add filenames only)**:
  shown when SFTP is set up.
  Episodes that are not in the library are looked up with the
  [SFTP search](downloads.md#searching-the-server),
  and only their file names are added;
  no download starts.
  Their rows show as missing,
  and playing one opens the download picker
  (see [Downloads](downloads.md)).

"Next" looks up the files and shows the shows it found,
all selected, with their episode files.
Deselect shows you do not want and press "Add".

## AniList Search

This tab adds episodes of a single show.

1. Type a title, an AniList URL or an AniList id.
   The search starts once you type three characters.
2. Pick the show.
   The start episode is set to the episode after your AniList progress,
   at most the show's last episode,
   or to 1 when the show is not on your list.
3. Set the start episode and the episode count, at most 20,
   and choose whether to also search SFTP,
   as on the AniList Progress tab.
4. "Next" shows the files it found; "Add" adds them.

## Dropping files on the playlist

Files dragged from a file manager can be dropped straight onto the playlist,
at the position you choose.
konkikai adds their file names, not the files themselves.
See [Dropping files from your computer](playlist.md#dropping-files-from-your-computer).

## Adding from a row

The row menu of a playlist entry can add episodes next to it:
"Add episode N+1" and the AniList-based next episode.
See [The row menu](playlist.md#the-row-menu).
