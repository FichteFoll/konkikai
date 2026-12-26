# Downloads

konkikai can fetch episodes from an SFTP server into a download folder on the host,
where the playlist finds them by name.
You browse the server or search it,
either with konkikai's built-in search or with a search script of your own,
and konkikai downloads the chosen files with curl,
two at a time by default.
A file can be played while it is still downloading.

## Setting up SFTP

On the host, fill in Settings, Library, "SFTP downloads", "Host"
with the server as `host`, `host:port` or `sftp://host:port`.
See [configuration](configuration.md) for the default port.
Environment variables can override the host and the port,
see [configuration](configuration.md).

> [!IMPORTANT]
> Set the host in the settings even when an environment variable overrides it:
> the UI shows its download features only while that setting is filled in.

Then fill in "Username" and "Password" next to it.
konkikai saves the password in the keyring of your system,
which is the Credential Manager on Windows
and the Secret Service on Linux, provided by GNOME Keyring or KWallet for example.
It is saved for this server, port and username only,
so enter it again after changing one of them.
"Remove" deletes the saved password.

### Using `.netrc`

Leave "Username" empty to keep the login in `.netrc` in your home directory instead
(`%USERPROFILE%\.netrc` on Windows),
for example on a system without a keyring.
With a username but no saved password,
konkikai uses the entry in `.netrc` if it is for the same username.

The machine name may be the host,
`host:port`, `sftp://host` or `sftp://host:port`,
so a line written for lftp works as well:

```
machine sftp://files.example.org:22 login alice password secret
```

On Linux, make the file readable only by you (`chmod 600 ~/.netrc`):
Python's `netrc` module, which konkikai reads it with,
refuses a file that other users can read.

### Requirements

> [!WARNING]
> konkikai does not verify the server's host key.

Downloads run `curl`, which must support SFTP:
`curl -V` lists `sftp` among its protocols.
The [Windows package](windows.md#sftp-downloads) includes one;
otherwise konkikai uses the first such `curl` on `PATH`.
The `curl.exe` that comes with Windows does not support SFTP and is skipped.

## Browsing the server

With the host set, the "Browse" tab of the add sheet shows an "SFTP" chip
that lists the server one folder at a time.
Adding SFTP files to the playlist queues their downloads.
See [adding media](adding-media.md) for the add sheet.

Hidden files are not listed,
and a folder shows at most 2000 entries.
Folder listings are kept for 10 minutes;
the refresh button reads them again.

## Searching the server

The SFTP search is used by

- the add sheet's SFTP search,
- "Also search SFTP" in the AniList tabs of the add sheet, and
- the episode download picker (see [Downloading an episode](#downloading-an-episode)).

konkikai searches the server itself with its built-in search,
unless a [search script](#the-search-script) is set,
which then takes precedence.

### The built-in search

Without a search script,
konkikai reads the server once
and keeps a list of its video files for 30 minutes,
counted from when the reading finished.
It starts at Settings, Library, "SFTP downloads", "Search folder" on the host
(`downloads.index_root`, see [configuration](configuration.md));
left empty, it starts at the SFTP home folder.
The refresh button of the SFTP browser also discards the list,
so the next search reads the server again.

The first search waits while the server is read.
Hidden files and folders are skipped,
and symlinked folders are not followed.

A file matches when its path contains every word of the query,
ignoring case,
with dots, underscores, dashes, colons, brackets and other punctuation counting as spaces:
`Frieren - NCED 02` finds `Frieren.NCED.02.mkv`,
and `Re:Zero` finds `Re Zero`.
A search shows at most 50 results, sorted by path, ignoring case.

Reading stops at these limits:

- 8 folder levels below the search folder,
- 50,000 video files,
- 60 seconds for the whole read.

Folders with more than 2000 entries are read in part.
A hit limit keeps what was read so far,
and the add sheet's SFTP search shows a warning below the results,
or below "No matches" when nothing matched.
Setting a search folder narrows the read.

A search waits at most about 90 seconds for the read,
and then says that the server is still being read;
the read itself goes on, and a later search uses its result.
When the search folder cannot be read,
the search says why,
and konkikai tries again only after a minute.

> [!TIP]
> For a large server, use a search script.
> It can look up the files in an index file or a database
> instead of reading the whole server.

### The search script

A search script that you provide
can look up the files in whatever way suits your server,
for example in an index file or a database.
Set it in Settings, Library, "Search script" on the host,
or with an environment variable (see [configuration](configuration.md)).

#### Contract

- **Lookup**: an absolute path (`~` is expanded) is the reliable form
  and is used when it is a file.
  A relative value is resolved like a command:
  next to `konkikai.exe` in the Windows package first,
  then on `PATH`.
  A value with a directory part is taken relative to the working directory,
  and on Windows the search for a bare name includes the working directory too.
- **Arguments**: the script gets the query as its only argument.
  Runs of whitespace in the query are collapsed to one space,
  and queries shorter than 2 characters are not run.
- **Query**: the add sheet's SFTP search passes the text you typed.
  The AniList tabs pass the show's title and the episode with two digits,
  such as `Example Show X 05`.
  The download picker passes the file name
  without extension, bracketed groups, a `(year)`,
  release tags such as `1080p` or `x265`,
  and a trailing `S1`,
  with dots and underscores turned into spaces;
  for an entry with neither an episode number nor a special or OVA, OAD or ONA type,
  such as a movie,
  it passes the show's title.
- **Output**: one path on the SFTP server per line on standard output,
  for example `/anime/Example Show X/Example Show X - 05.mkv`.
  Blank lines are skipped and surrounding whitespace is trimmed.
  The last path segment is the file name.
  konkikai uses at most the first 50 lines.
- **Timeout**: a script still running after 60 seconds is stopped,
  and the search finds nothing.
- **Exit status**: a non-zero exit status is only logged, together with the end of standard error;
  the lines printed before are still used.
- **Script types**:
  - `.py` files run with Python when they are not executable, and always on Windows.
    A checkout uses konkikai's own Python;
    the Windows package needs `python`, `python3` or `py` on `PATH`.
    An executable `.py` file on Linux runs through its shebang line.
  - `.ps1` files run with PowerShell, on Windows only.
  - `.bat` and `.cmd` files are refused on Windows,
    because `cmd.exe` would interpret characters of the query.
  - Any other file runs directly and must be executable.

See [Windows](windows.md) for search scripts on Windows.

#### Example

A minimal script that searches a list of the server's files,
kept in a text file with one remote path per line:

```python
#!/usr/bin/env python3
"""Print the remote paths that contain every word of the query."""
import sys
from pathlib import Path

INDEX = Path.home() / "sftp-files.txt"

words = sys.argv[1].casefold().split()
for line in INDEX.read_text(encoding="utf-8").splitlines():
    if all(word in line.casefold() for word in words):
        print(line)
```

## The download queue

The Downloads button in the header shows the overall state:
a ring with the progress and the number of downloads running or waiting,
a pause sign when everything left is held or paused,
a check mark when all downloads are done,
and a warning sign after a failure or an abort.
It opens the download list,
with the pending downloads under "Queue"
and the others under "Finished".
LAN clients see and control the same list.

### Queue

konkikai runs the first two downloads of the queue that are not held or paused;
the host sets how many in Settings, Library, "SFTP downloads", "Parallel downloads"
(see [`downloads.max_concurrent`](configuration.md#downloads)).
"Speed limit per download" next to it caps the bandwidth of each download
(see [`downloads.speed_limit`](configuration.md#downloads)).
New downloads join at the end.
Drag a row by its grip to change the order;
Escape cancels the drag.
When a download moves above a running one,
the running one stops, keeps its partial file,
and continues once it is among the running ones again.

Each row offers actions by state:

- Downloading: "Pause download" stops curl and keeps the partial file and the place in the queue.
  "Abort download" stops it and deletes the partial file.
- Queued: "Hold in queue" keeps the place but does not start the download.
  "Remove from queue" drops it;
  a partial file from an earlier run stays on disk.
- Held or paused: "Resume download" lets it run again from its place.
  "Abort and delete partial file" drops it and deletes the partial file.

A pause or an abort takes effect once curl has stopped,
which can take a few seconds.

### Finished

Finished rows show the size of a completed download,
the error of a failed one,
or that it was aborted.
A failed download offers "Resume download",
which continues from its partial file if there is one
and starts over otherwise.
Only a partial file whose remote path is unknown cannot be resumed
(see [Partial files](#partial-files)).
"Clear completed" removes the finished rows from the list.
A failed download is also announced as a toast,
or as a system notification while the page is in the background
(see [notifications](anilist.md#notifications)).

The list lives in the host's memory.
When konkikai stops, the running downloads stop and keep their partial files,
and queued or held downloads without a partial file are forgotten.
The next start lists every partial file it can resume as a paused download.

## Partial files

curl writes straight to the final file name,
so mpv can play a file while it is still downloading.
A hidden marker file `.<name>.incomplete` next to it
marks it as partial and holds its remote path.
The playlist shows such files as "Partial" (see [the playlist](playlist.md)).

Playing a partial file from the download folder
moves its download to the top of the queue and resumes it,
with the toast "Resuming download of ...".
"Resume download" in the playlist row menu resumes it as well,
without moving it to the top.
A partial file whose marker has no remote path, written by an older version,
cannot be resumed;
playing it lists it as a failed download,
and the row menu opens the download picker instead.

When a room plays a file that is still missing or too short,
konkikai waits for the download, see [rooms](rooms.md).

## Downloading an episode

"Download" in the playlist row menu
appears while the SFTP host is set
and the row's file is missing.
For a partial file, the menu offers "Resume download" instead,
which opens the picker when the remote path is unknown.
"Download" opens the "Download episode" picker,
which lists the files of the same episode:
local files in the media directories
and the results of the SFTP search,
with the same series, season and episode as the row.
An entry with neither an episode number nor a special or OVA, OAD or ONA type,
such as a movie,
lists files of the same show with neither.
A special, such as `NCED 2` or `SP 1`, lists only the same special,
and an OVA, OAD or ONA file only files of the same type and episode
(see [File names](file-names.md#special-episodes)).
The tags tell what picking a file does:

- "playlist file": the file the row names; listed first.
- "on disk": the file is complete locally; nothing is downloaded.
- "partial": a partial download; picking it resumes it.
- "cannot resume": a partial file without remote path; it cannot be picked.
- "remote": only on the server; picking it downloads it.

Complete local files come before partial ones, and those before remote-only ones.
When the SFTP search fails,
the picker shows why above the local files.
Picking a file other than the row's own
asks "Add to playlist?" to insert it below the row.

## The download folder

Downloads go to Settings, Library, "SFTP downloads", "Download folder"
(see [configuration](configuration.md) for its default),
each file directly in that folder under its own name.
A file that is already complete there is not downloaded again.

While no media directories are set,
the download folder is the only media directory,
so playlist entries find downloaded files by name.
An explicitly empty list of media directories switches the library off instead.
If you set media directories,
include the download folder,
so that downloaded files are still found.
See [configuration](configuration.md) for both settings.
