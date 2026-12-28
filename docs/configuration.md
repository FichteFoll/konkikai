# Configuration reference

Every setting in `config.toml` can be changed in the app's settings,
so most users never need to open the file.
This page is for power users who edit `config.toml` by hand,
start konkikai with flags or environment variables,
or want to know where konkikai keeps its files.

## The config file

konkikai keeps its settings in `config.toml`:

- Linux: `$XDG_CONFIG_HOME/konkikai/config.toml`
  (`XDG_CONFIG_HOME` defaults to `~/.config`)
- Windows: `%APPDATA%\konkikai\config.toml`

Set `KONKIKAI_CONFIG` to use another path.

A missing file, table or key means the default,
and konkikai does not fill in defaults:
it writes only the keys you change.
Saving a setting in the UI edits the file in place
and keeps your comments, key order and formatting.
Clearing a field of the Library or AniList tab removes its key,
so the default applies again;
clearing "Media directories" or "Link title hosts" instead stores an empty list,
which disables the local library or the lookup of link titles
(see [`[media]`](#media)).
A symlinked file, for example one kept in a dotfiles repository,
is written through and stays a symlink.

If the file is not valid TOML or a value has the wrong type,
konkikai reports an error that names the file,
and the key for a wrong type,
until the file is fixed.

## Example

The example shows every key with its default or a sample value:

```toml
[syncplay]
server = "syncplay.pl:8999"         # "host:port"
name = "Anonymous"
room = "default"
recent_rooms = [{ server = "syncplay.example.org:8999", room = "friday" }]
only_switch_to_trusted_domains = true
trusted_domains = ["youtube.com", "youtu.be"]

[media]
directories = ["~/Videos"]          # unset: the download directory
series_titles = ["Example Show X"]
name_rules = ['s/^(Example Show X) (\d+) - .*?(v\d+)?\.mkv$/$1 - $2$3.mkv/']
resolve_link_titles = true
link_title_hosts = ["youtube.com", "youtu.be", "vimeo.com"]

[downloads]
ftp_host = "sftp.example.org"       # unset: no SFTP
ftp_user = "alice"                  # unset: login from ~/.netrc
download_dir = "~/Downloads/konkikai"
search_script = "~/bin/search-catalog"
index_root = "/anime"               # unset: the SFTP home folder
max_concurrent = 2                  # 1 to 10
speed_limit = "5M"                  # per download; unset: unlimited

[mpv]
path = ""                           # empty: see "mpv" below
args = ""                           # extra command-line arguments

[anilist]
sync = true
position_percent = 50.0             # 0 < value <= 100
played_percent = 25.0               # 0 < value <= 100
```

## Who can change what

The settings sheet groups the keys by tab.
"Host only" means that only the host UI can change the key;
the remote UI (a browser on another device, see [LAN clients](lan-clients.md))
either does not show it or is refused.

| Key | Where in the app | Who |
|-----|------------------|-----|
| `syncplay.server`, `syncplay.room` | the room join control | host only |
| `syncplay.name` | Room, "Username" | host only |
| `syncplay.recent_rooms` | the room join control, Room, "Recent rooms" | host only; a successful join adds or moves its pair to the top |
| `syncplay.only_switch_to_trusted_domains`, `syncplay.trusted_domains` | Room, "Only switch to trusted domains" and "Trusted domains" | host only |
| `media.directories` | Library, "Media directories" | host only |
| `media.series_titles` | Library, "Series titles" | host only; "Correct series title" adds one for everyone |
| `media.name_rules` | Library, "File name rules" | host only |
| `media.resolve_link_titles`, `media.link_title_hosts` | Library, "Look up link titles" and "Link title hosts" | host only |
| `downloads.ftp_host`, `downloads.ftp_user`, `downloads.index_root`, `downloads.download_dir`, `downloads.max_concurrent`, `downloads.speed_limit` | Library, "SFTP downloads", "Host", "Username", "Search folder", "Download folder", "Parallel downloads" and "Speed limit per download" | host only |
| `downloads.search_script` | Library, "Search script" | host only |
| `mpv.path`, `mpv.args` | Playback, "mpv binary" and "mpv arguments" | host only |
| `anilist.sync` | AniList, "Update AniList from playback" | host only |
| `anilist.position_percent`, `anilist.played_percent` | AniList, "Progress rule" | everyone |

The Library and Playback tabs are shown in the host UI only.

## When changes take effect

Changes saved in the UI take effect at once,
except for `mpv.path` and `mpv.args`,
which apply when mpv is started, that is, on the next start of konkikai,
and `downloads.speed_limit`,
which applies to downloads as they start.

konkikai reads most keys from the file whenever it needs them,
so hand edits take effect at once as well, with these exceptions:

- `syncplay.server`, `syncplay.name` and `syncplay.room`
  are read when konkikai connects at startup;
  hand edits apply on the next start.
- `media.series_titles` and `media.name_rules` are loaded once;
  hand edits apply on the next start
  (see [File names](file-names.md#when-changes-take-effect)).
- `media.resolve_link_titles` and `media.link_title_hosts` are loaded once as well;
  hand edits apply on the next start.
- `mpv.path` and `mpv.args` apply on the next start.
- `downloads.max_concurrent` applies with the next change of the download queue,
  such as a download that is queued, finishes or is paused.

## `[syncplay]`

- `server`: the Syncplay server as `host:port`, default `syncplay.pl:8999`.
  IPv4 addresses and host names only.
- `name`: the name you are shown as in the room, default `Anonymous`.
  Changing it in the UI rejoins the room under the new name.
- `room`: the room joined at startup, default `default`.
  Joining a room in the UI stores it here.
- `recent_rooms`: the server/room pairs offered by the join control, newest first,
  as a list of inline tables `{ server = "host:port", room = "name" }`.
  A pair is saved, or moved to the top,
  when the server accepts a join,
  but not for the fallback room `default` joined while `room` is unset.
  Pairs are removed only from the settings,
  and the list has no limit.

  Older configs without `recent_rooms` have `saved_servers` and `saved_rooms` instead.
  konkikai reads them as pairs:
  if `server` (default `syncplay.pl:8999`) and every entry of `saved_servers`
  name the same server,
  the `room`, when it is set, and every saved room are paired with that server;
  otherwise only `server` and `room` make a pair.
  The next save of `recent_rooms`, such as the first successful join,
  drops `saved_servers` and `saved_rooms`.
- `only_switch_to_trusted_domains`: default `true`.
  With it on, konkikai opens URLs from the shared playlist on its own
  only when their domain is in `trusted_domains`.
- `trusted_domains`: default `["youtube.com", "youtu.be"]`,
  the same defaults as the official Syncplay client.
  See [Rooms](rooms.md) for the syntax and how untrusted URLs are handled.

  While `media.resolve_link_titles` is on,
  konkikai also asks the servers on these domains for the file names of links,
  whether or not `only_switch_to_trusted_domains` is on
  (see [Direct links](file-names.md#direct-links)).
  It follows redirects only within these domains
  and does not send user names and passwords from the URLs.
  After a hand edit of the list,
  the playlist reads its links anew with its next change.

## `[media]`

- `directories`: where konkikai looks up playlist files by name
  and what the add sheet browses.
  While the key is not set, the download directory is the only media directory.
  An explicitly empty list, `directories = []`, disables the local library.
- `series_titles`: series names that the file name parser gets wrong.
  See [File names](file-names.md#series-titles).
- `name_rules`: rules that rewrite file names before they are parsed.
  See [File names](file-names.md#file-name-rules).
- `resolve_link_titles`: default `true`.
  konkikai looks up the titles and thumbnails of links on the hosts of `link_title_hosts`
  with yt-dlp, which must be installed and contacts the site of each link.
  It uses the same yt-dlp as mpv, see [`[mpv]`](#mpv).
  It also asks the servers of other links for their file names,
  without yt-dlp and only on `syncplay.trusted_domains`
  (see [Direct links](file-names.md#direct-links)).
  `false` turns both off.
- `link_title_hosts`: the hosts whose links are looked up, as host names such as `youtube.com`.
  Subdomains are included, and a leading `www.` is ignored.
  The default is `youtube.com`, `youtube-nocookie.com`, `youtu.be`, `vimeo.com`,
  `x.com`, `twitter.com`, `reddit.com` and `redd.it`.
  An explicitly empty list, `link_title_hosts = []`, means no host.
  Invalid host names in the file are skipped with a warning.

  Links on a listed host are not matched to AniList automatically.
  The same goes for links on the default hosts,
  also when they are not in the list or the lookup is off.
  A link whose title is known can be matched by hand,
  see [Links to videos](anilist.md#links-to-videos).

When `resolve_link_titles` or `link_title_hosts` has the wrong type,
the lookup is off, and konkikai logs a warning.

## `[downloads]`

See [Downloads](downloads.md) for how SFTP browsing, the search
and the download queue work.

- `ftp_host`: the SFTP server, as `host`, `host:port` or `sftp://host:port`.
  There is no default; without a host, SFTP browsing and downloads are off.
  The port defaults to 22.
- `ftp_user`: the username on the SFTP server.
  Its password is not in this file but in the keyring of the system.
  Unset, username and password come from `~/.netrc`;
  see [Setting up SFTP](downloads.md#setting-up-sftp).
- `download_dir`: where downloads are stored, default `~/Downloads/konkikai`.
  It is also the media directory while `media.directories` is not set.
- `search_script`: a program that searches the SFTP server's catalog.
  Best an absolute path (`~` is expanded);
  see [Downloads](downloads.md#contract) for how a relative value is looked up.
  Unset, konkikai searches the server itself,
  see [the built-in search](downloads.md#the-built-in-search).
- `index_root`: the folder on the SFTP server where the built-in search starts reading,
  for example `"/anime"`.
  Unset, it starts at the SFTP home folder.
  It is not used while `search_script` is set.
- `max_concurrent`: how many downloads of the queue run at the same time,
  a whole number from 1 to 10, default 2.
  A change applies to the running queue at once:
  a higher value starts waiting downloads,
  a lower one stops the downloads beyond it and keeps their partial files.
- `speed_limit`: the most bytes per second one download may take,
  as a whole number with an optional `K`, `M` or `G` suffix (powers of 1024),
  for example `"500K"` or `"5M"`.
  It is passed to curl's `--limit-rate`, so it applies to each download separately,
  and the total is at most `max_concurrent` times the limit.
  A running download keeps the limit it started with
  until it is paused and resumed or restarts otherwise.
  Unset, downloads are not limited.

## `[mpv]`

- `path`: the mpv binary, as a path (`~` is expanded) or a command name on `PATH`.
  When empty, konkikai uses, in this order:
  `mpv.exe` or `mpv` next to `konkikai.exe` or in an `mpv` folder beside it
  (Windows package only),
  then `mpv` or `mpv.exe` on `PATH`.
  When a configured path does not exist, mpv does not start.
  The UI still comes up, so that you can fix the path and restart.
- `args`: extra mpv command-line arguments, for example `--profile=anime`
  to apply a profile of your `mpv.conf`.
  On Linux they are split like a shell would (quotes, backslash escapes);
  on Windows, double quotes keep a value with spaces together.
  Flags that konkikai needs to control mpv are dropped with a warning:
  `--input-ipc-server`, `--idle`, `--no-idle`, `--force-window`,
  `--keep-open`, `--no-keep-open` and `--no-terminal`,
  with or without a value.
  This guards against accidents and is not a security boundary.

konkikai looks for yt-dlp where mpv does:
for each of the names `yt-dlp`, `yt-dlp_x86` and `youtube-dl`,
first in mpv's config directory, then (on Windows) next to `mpv.exe`, then on `PATH`.
On Windows, the files end in `.exe`.
While mpv does not answer, only `PATH` is searched.

There is no setting of konkikai's own for it.
To use another yt-dlp in both, set mpv's option `ytdl_path`
to a path, or to several names or paths separated by `:` (`;` on Windows), in one of these places:

- `args`, for example
  `args = "--script-opts-append=ytdl_hook-ytdl_path=/opt/yt-dlp/yt-dlp"`
- your `mpv.conf`: `script-opts-append=ytdl_hook-ytdl_path=/opt/yt-dlp/yt-dlp`
- `script-opts/ytdl_hook.conf` in mpv's config directory: `ytdl_path=/opt/yt-dlp/yt-dlp`,
  which counts only when `script-opts` does not set it

konkikai starts mpv with `--idle=yes --force-window=yes --keep-open=yes --no-terminal`
and its own IPC socket.
Everything else in your own `mpv.conf`, and your mpv scripts, still applies.

konkikai and mpv share one lifetime:
closing the mpv window stops konkikai.

## `[anilist]`

See [AniList](anilist.md) for how progress tracking works.

- `sync`: default `true`.
  `false` stops progress updates from playback for every account.
- `position_percent`: default `50`.
  An episode counts as watched once the position reaches this share of its length.
- `played_percent`: default `25`.
  It also counts only once at least this share of its length was actually played.

Both percentages must be greater than 0 and at most 100.
The UI rejects other values;
an out-of-range value in the file means the default.

## Command-line flags

The `konkikai` command, also runnable as `python -m konkikai`, takes these flags:

- `-v`: debug logging.
- `-vv`: trace logging, which adds the Syncplay messages repeated on every ping,
  about once per second.
- `--app`: open the host UI in a window of its own,
  in the app mode of Microsoft Edge, Google Chrome or Chromium,
  with a browser profile of its own (see [Files](#files)).
  Closing the window stops konkikai and mpv,
  and stopping konkikai closes the window.
  konkikai exits when it finds none of these browsers.
- `--port N`: the loopback port of the host UI, default 5000, or 0 with `--app`.
  `--port 0` reuses the port of the last start, or picks a free one.
  When the port is busy, konkikai picks a free one and logs the URL.
  The port in use is saved in `loopback_port` (see [Files](#files)).
- `--lan`: start the LAN listener on port 8080 right away,
  as `KONKIKAI_LAN` does.
  konkikai exits when it cannot start it.
- `--version`: print the version and exit.

Unknown flags are ignored.

Reusing the port matters because the browser keeps its storage per origin:
on a new port, the host UI forgets its theme, its other device settings
and its AniList login.

In a checkout, `mise run serve` starts `konkikai` without flags,
and `mise run serve --app` passes a flag on.

The Windows package's `konkikai.exe` takes the same flags and always runs with `--app`.
It has no console, so `--version` prints to its log (see [Logging](#logging)).

## Environment variables

| Variable | Effect |
|----------|--------|
| `KONKIKAI_CONFIG` | path of `config.toml` |
| `KONKIKAI_LAN` | `1`, `true`, `yes` or `on` starts the LAN listener at startup, as `--lan` does |
| `KONKIKAI_WWW` | directory of the built web UI (the folder with `index.html`); without it, konkikai uses the build of the checkout or the package |
| `KONKIKAI_SEARCH_SCRIPT` | overrides `downloads.search_script` |
| `SFTP_HOST`, `FTP_HOST` | override `downloads.ftp_host`; `SFTP_HOST` wins |
| `SFTP_PORT`, `FTP_PORT` | override the SFTP port, also a port given in the host; `SFTP_PORT` wins |
| `FTP_TIMEOUT` | seconds; sets both the SFTP connection timeout for browsing (default 300) and curl's limit for a whole download (default none) |
| `FTP_DOWNLOAD_DIR` | overrides `downloads.download_dir` |
| `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` | base directories of konkikai's files on Linux, see [Files](#files) |
| `XDG_RUNTIME_DIR` | directory of mpv's IPC socket on Linux; without it, `konkikai-<uid>` in the system temp directory (`TMPDIR`, usually `/tmp`), or a new private temporary directory if that one is not a directory owned by the user |
| `NO_COLOR`, `FORCE_COLOR` | turn coloured log output off or on; `TERM=dumb` also turns it off; by default only terminals get colours |

Because `FTP_TIMEOUT` also limits a whole download,
a small value aborts long downloads.

konkikai itself sets `MPV_IPC_SOCKET` to the path of mpv's IPC socket
(the named pipe on Windows)
once mpv is ready.
Programs that konkikai starts afterwards inherit it, such as the search script,
so they can talk to the same mpv.
mpv itself is started before that and does not see it.

## Logging

konkikai logs to standard error only and keeps no log file on Linux.
`-v` and `-vv` raise the detail, see [Command-line flags](#command-line-flags).
With `-v`, every pause, unpause and seek requested through the web UI or HTTP API is logged
with the AniList name of the browser, if it is logged in,
its device and its address.
The Windows package writes its log to `konkikai.log` next to `konkikai.exe`,
overwritten on every start.

## Files

konkikai keeps its files in the directory their nature calls for,
each under a `konkikai` subdirectory.
On Linux these are the XDG directories
(`XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `XDG_DATA_HOME` and `XDG_STATE_HOME`
default to `~/.config`, `~/.cache`, `~/.local/share` and `~/.local/state`):

| File | Contents | Linux location |
|------|----------|----------------|
| `config.toml` | configuration | `$XDG_CONFIG_HOME/konkikai` |
| `anime-relations.txt` | download of erengy/anime-relations, refetched weekly | `$XDG_CACHE_HOME/konkikai` |
| `anilist_catalog.json` | AniList catalog and title map | `$XDG_CACHE_HOME/konkikai` |
| `link_titles.json` | looked-up titles, channels, thumbnail URLs and file names of links | `$XDG_CACHE_HOME/konkikai` |
| `anilist_sessions.json` | AniList tokens per browser | `$XDG_DATA_HOME/konkikai` |
| `anilist_overrides.json` | manual title mappings | `$XDG_DATA_HOME/konkikai` |
| `certs/` | LAN listener certificate | `$XDG_DATA_HOME/konkikai` |
| `notifications.json` | AniList notification log | `$XDG_STATE_HOME/konkikai` |
| `loopback_port` | last loopback port | `$XDG_STATE_HOME/konkikai` |
| `chromium-profile/` | browser profile of the `--app` window | `$XDG_DATA_HOME/konkikai` |

On Windows, `config.toml` lives in `%APPDATA%\konkikai`
and all other files in `%LOCALAPPDATA%\konkikai`,
so that certificates and tokens do not roam.

The cache may be deleted at any time.
Deleting `certs/` makes konkikai create a new certificate on the next LAN start,
see [LAN clients](lan-clients.md).

## Importing from Syncplay

konkikai can take over the settings of the official Syncplay client
from its `syncplay.ini`:
`~/.config/syncplay.ini` on Linux, `%APPDATA%\syncplay.ini` on Windows.

- On a start without `config.toml`, while `syncplay.ini` exists,
  the host UI offers the import.
  Declining is not remembered: the offer returns until `config.toml` exists.
- Settings, Room, "Import from Syncplay" runs it at any time, in the host UI.

The import copies these values, each only when the ini sets it:

- the server (`[server_data]` host and port; the port defaults to 8999)
  to `syncplay.server`
- the name and room to `syncplay.name` and `syncplay.room`
- the server and room as the first of `syncplay.recent_rooms`
- `onlySwitchToTrustedDomains` and `trustedDomains`
  to `syncplay.only_switch_to_trusted_domains` and `syncplay.trusted_domains`
- the media search directories to `media.directories`
- the player path to `mpv.path`, only when it names mpv
  (`mpv`, `mpv.exe` or `mpv.com`),
  since konkikai cannot drive other players

Syncplay's room list is not imported, since it belongs to no server,
and neither is its public servers list,
which is Syncplay's download of the public servers, not servers you entered.

The import merges into `config.toml`:
it overwrites only the keys it copies and keeps every other key and comment.
A changed name rejoins the room under that name.
