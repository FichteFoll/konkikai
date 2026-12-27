# Media internals

How the backend finds media files, parses their names,
picks download candidates, downloads over SFTP,
and fetches thumbnails, IMDb links and URL titles.
The user-facing side is described in [Adding media](../adding-media.md)
and [Downloads](../downloads.md),
name parsing from the user's side in [File names](../file-names.md),
and every setting and environment variable named here in [Configuration](../configuration.md).

Modules named here live in `backend/konkikai/media/`
unless a path says otherwise.

## Media index

The media roots are the existing directories of `media.directories`,
resolved and without duplicates (`browser._load_roots`).
`library.py` keeps one shared index of every regular file under them,
symlinks to files and hidden files included;
readers filter by the `hidden`, `symlink` and `video` flags of each `LibraryFile`.
It is the only code that walks a root,
since walking a large or rclone-mounted library is expensive.

The index is rebuilt when the roots change,
after `library.invalidate()`,
or when a reader asks for a snapshot younger than a given age.
`library.lookup` finds files by base name;
a name the index does not know, or whose file is gone,
makes it walk again if the index is older than `MISS_REFRESH_S` (30 s),
so a file copied in by hand shows up within that time.
One walk runs at a time,
and a walk slower than `SLOW_WALK_S` (5 s) is logged at INFO.
An unreadable root, such as an rclone mount that is down,
empties its part of the index and is warned about at most every 10 minutes
(a bare literal in `library._walk`).

Code that creates or deletes files under a root calls `invalidate()`,
for example the downloads when a file gets its first bytes, completes, or is deleted.
`browser.request_rescan` rebuilds the index in a background thread,
at most once per `_BASENAME_RESCAN_MIN_INTERVAL` (600 s) unless forced;
`POST /api/media/rescan` and `media/warmup.py` request it.

`POST /api/media/available` tells the playlist which entries exist:
an existing absolute path, or a base name found in the index
(the same rules mpv's file resolution uses).
URLs, `user@host` names and separators count as present.
An available file whose base name has an `.incomplete` marker in the download directory
is also reported as partial.

## Browsing and search

- `GET /api/media/list` lists one directory of a root.
  Client paths are confined to the root:
  `..`, absolute paths and symlink escapes are refused (`browser._safe_join`).
  Hidden entries and symlinks are left out,
  directories come before files, both sorted case-insensitively,
  and the list is cut to `MAX_ENTRIES` (500) after sorting, with `truncated` set.
- `GET /api/media/search` matches a case-insensitive substring of the base name,
  at least 2 characters,
  against the video files of the index that are neither hidden nor symlinks,
  using a snapshot no older than `MISS_REFRESH_S`.
  It returns at most `MAX_SEARCH_RESULTS` (400) hits.
  Video files are those with an extension in `browser._VIDEO_EXT` (`browser.is_video_filename`).
- `GET /api/ftp/list` lists one SFTP directory, without hidden entries,
  directories first, cut to 2000 entries (a bare literal in `sftp.listing._list_sftp_dir`).
  Listings are cached per host, port and directory for `LIST_CACHE_TTL_S` (600 s);
  `refresh=1` discards the whole cache first.
- `GET /api/ftp/search` (`sftp.search.unified_search`) takes the whitespace-normalised query,
  at least 2 characters,
  and runs the search script when one is set,
  or else answers from the index (`sftp.index.search`) when an SFTP host is set,
  or else fails with `not_configured`.
  The script's contract is described in [Downloads](../downloads.md#contract).

The index (`sftp.index`) is kept per host, port and normalised search folder (`downloads.index_root`).
One build walks the server breadth-first through `sftp.listing.list_dir`,
one folder at a time,
so it holds the shared session only per folder,
uses and fills the listing cache,
and inherits its 2000-entry cap, which counts as a limit hit.
The walk stops at `INDEX_MAX_DEPTH`, `INDEX_MAX_FILES` and `INDEX_TIMEOUT_S`,
keeps the video paths read so far,
and each hit limit adds a warning to every search result.
A sub-folder that cannot be listed is skipped;
a failure on the search folder itself is stored
and answered with `index_failed` for `INDEX_FAILURE_TTL_S`.
An index is fresh for `INDEX_TTL_S` after its walk finished.
The build runs in a daemon thread that all searches share,
including a batch of queries from the AniList tabs.
Searches wait for it until a deadline stored with the build,
`INDEX_TIMEOUT_S + connection.SFTP_OP_TIMEOUT_S` after it started,
and then answer `index_building`, while the build goes on and stores its result.
`GET /api/ftp/list?refresh=1` calls `sftp.index.clear()`,
which drops the stored result and the running build
and bumps a generation counter;
a build stores its result only while its generation is still current,
so a walk running during the refresh,
or replaced by a build for another key,
stops before its next folder and stores nothing.
A stored result is used only while it is fresh,
also by a search that waited for a build that was then replaced.
At most `MAX_RESULTS` (50) matches are returned, with `truncated` set when more matched.

SFTP browsing and the size lookups of queued downloads share one paramiko session
(`sftp.connection.with_sftp`), used by one operation at a time.
It is closed after `SFTP_IDLE_TIMEOUT_S` (60 s) without use,
each operation times out after `SFTP_OP_TIMEOUT_S` (30 s),
and a dropped connection is reopened once per operation.
Its banner and authentication timeouts come from `FTP_TIMEOUT`
(`sftp.connection._connect`; see [Configuration](../configuration.md)).
`sftp.connection.parse_endpoint` reads the host and port.
`sftp.credentials.login` returns the username and password:
those of the setting and the system keyring (through the `keyring` package),
or else those in `~/.netrc`.
The keyring entry names the host and port,
so a password is never sent to a server it was not entered for.
`/api/ftp/password` is host only, saves or removes the password
and only reports whether one is saved.

## Parse pipeline

`parse.py` reads release file names with aniparse.
Every name is reduced to its base name first (`parse.file_name`),
for URLs the last segment of the URL path,
and percent-decoded.
For a direct link it answers the file name its server sends, as it is, once that is known
(see [File names of direct links](#file-names-of-direct-links)).
The playlist displays, `targets.episode_of`, `overrides.series_key`
and the download candidates all read that name.
Then:

1. The file name rules rewrite it (`name_rules.apply`).
2. aniparse parses the result with the configured series titles.
3. When that finds no episode,
   it is parsed again with the titles and synonyms of the AniList catalog added
   (`series_titles.derived`),
   and that result is used if it has an episode.

Each playlist entry's display is `display_of`,
the fields the UI shows:
`title` (the series title with its year, and its season from 2 on),
`episode`, `episodeTitle` (unless it repeats the title), `year`
and `kind`,
each `null` when unknown,
or the whole display `null` when the parse has nothing to show,
which is every display of a file without aniparse installed.
`kind` names a special episode (`episode_kind`, such as `NCED 2`, `SP 1` or `Episode 12.5`),
the type of an OVA, OAD or ONA file,
or the content type a regular episode is tagged with, such as `NCOP` of `03 (NCOP)`.
`is_special` accepts an `sp` or `special` type,
a content type without a whole episode number,
and an episode number that is not a whole number from 1;
for those, `episode`, `episode_number` and `targets.episode_of` are `None`.
`display_of` builds it from the same parse result as `episode_number`,
so the UI follows the file name rules and series titles,
and its episode always matches the AniList progress.
The frontend only formats it,
as the `EPnn` label and "?" for an episode without a title.

The `playlist` event and `GET /api/syncplay_playlist` carry `display`
for every playlist entry as `displays` (`parse.playlist_displays`),
keyed by the entry as it stands in `playlist`.
Section markers get no key.
The URLs of links to video sites are not parsed.
Their display has the video's title or, until that is known, a placeholder such as "YouTube video",
and `null` for the other fields above.
Only a link matched to AniList by hand can have an `episode`, read from its title,
and its `title` is then the series title, if aniparse finds one.
The display of every such link has three more fields:
`videoLink` (always `true`),
`titleResolved` (`false` for a placeholder)
and `channel` (the name of the channel, `null` when unknown);
see [URL titles](#url-titles).
The display of any other link is never `null`
and has the name that was read (`parse.file_name`) as `fileName`,
which the playlist filter searches,
as the frontend cannot tell the file name its server sends from the URL.

Caches:

- `name_rules._apply_cached` keeps up to 8192 rewritten names,
  `parse._parse_name` and `parse._parse_fallback` up to 2048 parse results each
  (bare `lru_cache` sizes),
  keyed by the rewritten name and the revisions of the titles in use.
- One `aniparse.Aniparse` instance is built per revision of the configured titles,
  and one per revision pair for the fallback,
  so the titles are indexed once rather than per parse.

The rules and the configured titles are loaded from `config.toml` on first use
and replaced when they are saved from the app or a series title is added.
Each change gets a new revision, which starts at the clock in milliseconds,
so a restart is a change as well.
The catalog has a names revision that grows whenever its titles or synonyms change.
The link title settings have a revision too,
because their hosts decide which entries are matched to AniList (see [URL titles](#url-titles)),
and it also grows with the file names of [direct links](#file-names-of-direct-links)
and when the trusted domains change.
`parse.revision()` sums them up;
it is the value of the `parsing` event topic (`web/server.py`),
which the catalog notifies when its names changed,
`resolve_title.py` when the file name of a direct link was found or changed,
and the settings routes when the rules, titles, link title settings or trusted domains changed.
The same changes also mark the `playlist` and `subplaylists` topics,
which then carry the new display fields.
All of them but a change of the catalog also forget the AniList episodes already handled,
as the playing file may now belong to another show.

Other consumers of `parse._parse_cached` are the AniList series key
and episode (`anilist/catalog.py`, `anilist/targets.py`)
and the download candidates below.

## Download picker candidates

`candidates.py` answers `GET /api/media/episode-candidates?name=`,
the files of the same episode as a playlist entry:

- The entry's identity is an `EpisodeKey`:
  the series words of the aniparse title as `anilist/catalog.py` `title_key` folds them,
  the season (from aniparse, else from the title), the part (1 when unmarked),
  the episode number (`parse.regular_episode`),
  `None` for entries without one, such as movies and specials,
  and the kind (`parse.episode_kind`), `None` for regular episodes.
  The kind is casefolded and a leading `SP` is written as `Special`,
  so `SP 1` and `Special 1` are the same special.
- A file matches when its own key is equal.
  A cheap prefilter (`_prefilter`) first checks
  that the series words occur in the rewritten file name.
  An entry without a parsable title matches its exact file name only.
- Local candidates are the video files of the index that are not hidden,
  symlinks included, since mpv plays them.
  A file in the download directory with an `.incomplete` marker is partial
  and carries its remote path from the marker.
  A complete copy wins over a partial file of the same name.
- Remote candidates are the matching video files among the SFTP search's hits.
  The query is the entry's name without extension, bracketed tags,
  a `(year)`, release tokens such as `1080p`, and a trailing `S1`
  (`_search_query`, ported from the frontend's `lookupQueryFromFilename`),
  or the show title for entries with neither episode nor kind,
  or the plain name for entries without a parsable title.
  A failed search is reported in `remote_error`, keeping the local candidates.
- Order (`_order`): the exact file name first,
  then complete local files, then partial files, then remote-only files,
  each group by name, case-insensitively.

## Downloads

`sftp/downloads.py` keeps the download list (`_downloads`, keyed by the normalised remote path)
and one priority-ordered queue of pending downloads (`_order`).

### Queue

- The first `downloads.max_concurrent` (default 2) queue entries that are not paused run
  (`pump_download_queue`).
  `POST /api/settings` pumps the queue again when the value changes.
- A running download pushed out of that range by a move, a resume or a new entry
  at the front is *displaced*: curl is stopped, the partial file is kept,
  and the entry goes back to `queued` until it is in range again.
- Pausing a queued entry holds it; pausing a running one stops curl and keeps the partial.
  Both keep their place.
- Cancelling a queued entry removes it and leaves any partial file on disk.
  Cancelling a running or paused entry aborts it,
  which deletes the partial file and its marker.
- Queueing a path again resumes it when paused and moves it when an index is given.
  Queueing a path whose complete file already exists
  answers "Already downloaded" without downloading.
- Every queued download looks up its remote size in the background,
  at most two at a time (`_size_lookup_slots`).
- A failed download keeps its non-empty partial file and is `retryable`:
  queueing it again resumes from the partial file.

The list is pushed to every tab as the `downloads` event topic
and is readable through `GET /api/ftp/downloads`;
it never contains local paths, as LAN clients receive it too.

### curl

`_ftp_download` runs curl rather than paramiko,
since paramiko transfers aborted after a few megabytes on the SFTP server used:

```text
<curl> -sS -k --netrc-file <tmp> --connect-timeout 30 --max-time <FTP_TIMEOUT or 0>
     -C - -o <download dir>/<name> sftp://<host>:<port>/<path>
```

- `sftp/curl.py` `find_curl` picks the first curl whose `-V` output lists `sftp`,
  next to a frozen executable, in its bundle and then on `PATH`,
  and passes its full path:
  Windows would resolve a plain `curl` to the one in its system directory,
  which has no SFTP support.
- The credentials go into a temporary netrc file with mode 600,
  quoted for curl 7.84 and later, and deleted afterwards,
  so the password never appears on the command line.
- `-k` skips the host key check.
- `--max-time` comes from `FTP_TIMEOUT` (see [Configuration](../configuration.md)).
- `-C -` resumes from the size of an existing partial file.
- curl writes directly to the final file name,
  so mpv can play the file while it grows.

Before curl starts, a hidden marker `.<name>.incomplete` is written next to the file,
holding the normalised remote path
(markers of older versions are empty and cannot be resumed).
Once a new file has its first bytes,
the media index is invalidated,
so the playlist finds the growing file at once.
When no data arrives within `FIRST_DATA_WAIT_S` (120 s),
curl keeps trying and the index is invalidated once the download is done.
While curl runs, the entry's size is updated every `PROGRESS_INTERVAL_S` (1 s).
On success the marker is removed;
on failure an empty file and its marker are removed, a non-empty one is kept.

### Startup, shutdown and playback

- At startup `discover_partials` runs in a thread (`backend.py`)
  and lists every partial file in the download directory whose marker holds a remote path
  as a paused download, in name order.
- At shutdown `shutdown_downloads` drops queued and paused entries,
  kills running curl processes, keeps their partial files,
  and waits at most 5 s for the workers.
- When mpv starts playing a partial file from the download directory
  (`on_mpv_path`, fed by mpv's `path` property in `web/server.py`),
  its download is resumed at the top of the queue (`resume_partial_for_playback`).
  A partial file whose marker lacks the remote path
  is listed as a failed download that cannot be resumed.
  `POST /api/ftp/partial/resume` resumes a partial file by name.

### Notifications

Failed downloads (`download_failed`) and downloads resumed by playback (`download_resumed`)
are published to the notification log in `backend/konkikai/web/notifications.py`
for every browser,
kept in memory for `DOWNLOAD_TTL_S` (30 minutes) and not persisted.
A download stopped by an abort or a shutdown announces no failure.

## Thumbnails

`backend/konkikai/mpv/thumbnail.py` renders the now-playing thumbnail
served as `/thumb/<hash>.webp` (`web/server.py`),
where the hash is the URL-safe base64 MD5 of mpv's current `path`,
and of the image URL below once it is known;
a request for an older hash is redirected to the current one.
It needs `ffprobe` and `ffmpeg` on `PATH`.
The first usable source wins:
an image attachment (cover art), then an attached picture stream,
then a video stream, using ffmpeg's `thumbnail` filter over the first 180 s
on key frames only, retried on all frames when that fails.
For a link to a video site (`resolve_title.is_platform_url`), `path` leads to a web page,
so ffprobe is skipped and the image that yt-dlp names is used instead
(`resolve_title.thumbnail_url`, see [URL titles](#url-titles)).
The route answers 204 until that is known;
the `status` topic then carries the new hash, which makes the clients load the image.
When the image cannot be fetched, the route reports it to `resolve_title.thumbnail_failed`.
The result is a WebP of `THUMBSIZE` (512) pixels on the longer side.
Each ffmpeg step times out after `TIMEOUT` (60 s),
one generation runs at a time,
and the last `CACHE_SIZE` (5) thumbnails are kept in memory.
Without a thumbnail the route answers 204.

## IMDb links

`imdb.py` answers `GET /api/imdb_redirect?title=`
with a 302 redirect to an IMDb title URL,
or to IMDb's search page when no unique hit is found.
The row menu's IMDb link points at this route,
so IMDb is asked only when someone follows the link.
It answers 400 without a title and cuts a title over 200 characters to 200.
It asks the suggestion endpoint of IMDb's website (`SUGGEST_URL`, 6 s timeout)
with query variants built like the AniList ones
(season suffix, folded diacritics, no punctuation, shorter prefixes),
and picks an exact folded title (preferring TV series among equal names),
a unique containment, or a single hit.
Answers are cached for `TTL_SUCCESS` (6 hours) when found,
`TTL_SEARCH` (30 minutes) when not,
and `TTL_ERROR` (45 s) when IMDb could not be reached,
at most `_CACHE_MAX` (1024) titles.

## URL titles

`resolve_title.py` looks up the titles of links to video sites with `yt-dlp` (or `youtube-dl`),
using `yt-dlp -J --no-download --no-warnings --skip-download --no-playlist`
with a 45 s timeout.
Only URLs that `is_resolvable` accepts are looked up,
that is, `http` and `https` URLs on the hosts of `media.link_title_hosts`
and their subdomains, while `media.resolve_link_titles` is on,
so local paths and arbitrary URLs never reach yt-dlp;
credentials are dropped from the URL.

`yt_dlp.find` finds the program the way mpv's `player/lua/ytdl_hook.lua` does,
so that both use the same one;
[Configuration](../configuration.md#mpv) lists the places.
It asks the running mpv for its `script-opts` and, through `expand-path`, for its config directory,
and searches only `PATH` for the default names when mpv does not answer.
A lookup thread calls it before each run,
so a yt-dlp installed or moved later is found without a restart.
It waits for mpv, so it is never called by `link_info` or while a lock is held.

`link_info` is called for every video link while `displays` is built,
so it never waits:
it answers the known `LinkInfo` (title, scope and channel name),
or queues a lookup and answers `None`.
A title older than `REFRESH_S` (30 days), or dated in the future, is answered and looked up again.
Up to `_LOOKUP_THREADS` (5) daemon threads work through the queue,
with one yt-dlp process per link.
They start on demand and end when the queue is empty.
Right before a run, after yt-dlp was found, they check `is_resolvable` again,
so nothing queued earlier is run once the lookup is off.
Each new or changed title of a video link marks the `playlist` and `subplaylists` topics,
which then carry it to every client.

The outcomes are kept in memory for up to `_STORE_MAX` (4096) URLs.
A failed run, such as a timeout or a missing yt-dlp, is retried after `RETRY_S` (600 s) at the earliest,
when the display fields are built again,
or after the link title settings were saved.
A page without a title is not looked up again.
When looking up an old title again fails or finds none, the old one stays,
as the video may have been deleted,
and the next attempt follows the rules of a failed run.

The titles found are also kept in `link_titles.json` in the cache directory,
as `{"version": 1, "links": {<URL>: {"title", "scope", "channel", "fetchedAt", "thumbnail"}}}`,
oldest first and with `fetchedAt` in epoch seconds.
The file is loaded on the first `link_info` or `header_name`,
so a link in it is shown without running yt-dlp,
and written after every successful lookup, through a temporary file.
Failed lookups, pages without a title and running or upcoming live streams are left out.
Turning the lookup off or removing a host deletes nothing from the file,
but its titles are not shown until the link may be looked up again.

The same run finds the URL of the video's thumbnail,
which `thumbnail_url` answers without waiting, like `link_info`.
Only `http` and `https` URLs are taken.
`thumbnail` in the file is `""` when yt-dlp names none.
It is missing in entries of older versions,
and such a link is looked up again once its thumbnail is asked for, that is, when it plays.
A new or changed thumbnail URL marks the `status` topic.
Such URLs can expire,
so `thumbnail_failed` queues a new lookup for one that could not be fetched,
unless it was found less than `RETRY_S` ago.

`LinkInfo.scope` identifies the channel of a link:
`link:<site>:channel:<id>`,
or `link:<site>:video:<id>` (`link:url:<url>` when yt-dlp reports no id)
when the channel is not known for sure,
in which case the channel name is `None` as well.
The host of the link decides which field of yt-dlp's output holds the channel (`_channel_id`),
not its `extractor_key`,
as a YouTube video in a Reddit post is reported as `Youtube`
with the subreddit as its channel:

- YouTube: `channel_id`, when it has the form of one.
- X: `channel_id`, when it is numeric, as the screen name can change hands.
- Vimeo: `uploader_id`, as `channel_id` can be a curated channel.
- Reddit: `uploader`, unless it is `[deleted]`.
- Any other host is a site of its own, with `uploader_id` or else `channel_id`.

Two titles are not taken as they are:
a Reddit post's is read from `alt_title`, as yt-dlp cuts `title` to 72 characters,
and the date and time that yt-dlp appends to a running live stream's are dropped.

The two settings are loaded from `config.toml` on first use
and replaced by `POST /api/link_titles`, which stores only the keys it is given.
`GET /api/link_titles` answers the settings in use and whether yt-dlp is found.
When a setting in the file has the wrong type, the lookup is off,
as falling back to the default "on" could ignore a wish to turn it off.

Which links count as video sites is a separate question (`is_platform_host`):
the default hosts (`config.DEFAULT_LINK_TITLE_HOSTS`) always do,
and the listed hosts do as well, whether or not the lookup is on.
Links to video sites are never parsed as file names
and never matched to AniList automatically (`anilist/targets.py` `is_video_link`),
so turning the lookup off does not turn YouTube links into episodes.
Their titles are parsed for a match by hand, which applies to one `scope`,
see [Manual mappings and unmatching](anilist.md#manual-mappings-and-unmatching).

### File names of direct links

`resolve_title.header_name` answers the file name that the server of a direct link sends
in the `Content-Disposition` header.
It never waits either,
and shares the store, the queue, the threads and the cache file with the titles,
with the same rules for refreshing and retrying.
A server that names no file counts as a page without a title.
Names without `://` are answered at once, without a lock.
`parse.file_name` is its only caller, so that all readings of an entry see the same name.

A direct link is an `http` or `https` URL (`_direct_url`)

- that is no link to a video site (`is_platform_url`), which is checked first,
- on a domain of `syncplay.trusted_domains`,
  whether or not `syncplay.only_switch_to_trusted_domains` is on,
- while `media.resolve_link_titles` is on.

The domains are read from `config.toml` on every check:
when the name is asked for, when the link is taken from the queue, right before the request,
and for the target of every redirect.
When they cannot be read, no link is a direct link.
Credentials and the fragment are dropped from the URL.

`content_disposition.fetch_file_name` sends a `HEAD` request,
and only when that is answered with an error status a `GET` for the first byte,
whose body it does not read.
It follows a redirect only to a URL that is a direct link itself;
a refused redirect is a failed lookup.

A name is kept in `link_titles.json` as `<URL>: {"fileName", "fetchedAt"}`, next to the titles.
The version of the file is the same,
as an older konkikai skips such entries as malformed.

A change of `media.link_title_hosts` can turn a direct link into a video link or back.
What was found for the other kind then counts as unknown,
so the link is looked up again and the outcome replaces the entry, also when it is a failure.

A new or changed name raises `resolve_title.revision()`,
forgets the AniList episodes already handled (`anilist_sync.forget_reported`),
as they were read from the URL,
and then marks the `parsing`, `playlist` and `subplaylists` topics.
`POST /api/trusted_domains` and `POST /api/import_syncplay` do the same
when they changed the list of domains,
and `resolve_title.trusted_domains_changed` makes failed lookups due again,
as a refused redirect may be allowed now.

## Audio devices

`backend/konkikai/mpv/audio_devices.py` lists and switches the system's output devices
through `pactl` (PulseAudio or PipeWire), so it works on Linux only
and the UI hides its settings tab when the host runs Windows;
on Windows and without a reachable `pactl` the routes report `available: false`.
`GET /api/audio/sinks` lists the sinks with their volume and mute state,
`POST /api/audio/default_sink` sets the default sink
and moves every playing stream onto it unless `move_streams` is false,
and `POST /api/audio/sink_volume` and `POST /api/audio/sink_mute`
set a sink's volume (clamped to 0 to 150 %) and mute state.
Each `pactl` call times out after 8 s (12 s for listing the sinks).
