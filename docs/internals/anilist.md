# AniList internals

How the backend logs browsers in to AniList,
decides which accounts get progress updates,
matches playlist sources to AniList entries
and caches what it learns.
The user-facing behaviour is described in [AniList](../anilist.md);
the settings and files are listed in [Configuration](../configuration.md).

All modules named here live in `backend/konkikai/anilist/`
unless a path says otherwise.

## Sessions, holds and epochs

`sessions.py` stores one AniList access token per browser,
keyed by the browser's `X-Client-Id` header
(`web/client_identity.py`; without the header the key is `anon:<address>`).
Tabs identify themselves with `X-Tab-Id`.
The store is `anilist_sessions.json` in the data directory,
file version 2:
`browsers` (token, user id, name, avatar, score format, `saved_at`, `local`, `device`),
`accounts` (`forced`, `off_epoch` per AniList user id),
`notices` (why a browser was logged out)
and a global `epoch` counter.
It is written atomically through a temporary file,
because it holds access tokens and a torn write would drop every login.
The parsed file is cached by inode, mtime and size,
so edits by other programs are picked up on the next load.

Whether the watch tracker updates an account is decided per account,
not per browser:

- `forced` is a persisted flag.
  A login from the host UI sets it,
  and so does switching updates on from the host UI.
- A *hold* is a remote tab (`tab_id -> browser_id`) keeping its account on.
  Holds live in memory only, so a backend restart drops them.
  Switching updates on from a remote tab adds that tab's hold,
  and so does a login from a remote tab.
- An account is enabled while it is `forced` or has at least one hold
  (`enabled_accounts`).
- Switching updates off from anywhere clears `forced` and every hold.
- A tab sends a release beacon when it closes
  (`POST /api/anilist/sync/release`, IDs as query parameters,
  because `sendBeacon` cannot set headers).
  The release drops that tab's holds,
  and when it came from a remote tab it also clears `forced`,
  unless one of the account's browsers logged in over loopback (a *host account*).
  A release from the host UI changes nothing.

Every "off" (`set_enabled(False)`) advances `epoch`
and stamps the account with it as `off_epoch`.
A remote tab remembers in `sessionStorage` whether it held its account
and which `offEpoch` it saw
(`frontend/src/lib/player/anilist-hold.ts`).
After a reload or a backend restart it re-adds its hold
only while the account's `off_epoch` is unchanged,
so an explicit "off" from another device is never undone.
New accounts start at the current `epoch`,
and logging browsers out for one of the reasons below advances it as well,
so no remembered `off_epoch` matches an account logged in again later.

Browsers are logged out without being asked
when the host removes their account (`remove_account`, reason `removed`),
when AniList rejects their token (`drop_token`, reason `revoked`;
`sync.py` raises `TokenRejected` for "invalid token" or "unauthorized" errors),
and when the `exp` claim of their token has passed
(reason `expired`, checked on every load of the store).
A browser with a `device` label keeps a notice of the reason
until it logs in or out.

The client id lives in origin-scoped `localStorage`,
so a host browser whose loopback origin changes (a new port)
comes back with a new `X-Client-Id`.
`adopt_local_browser` therefore rebinds the newest `local` login
onto an unknown loopback client id,
and `set_browser` drops older host browsers of the same AniList user on a new host login.

`pick_browser` chooses the token that writes progress for an account:
a loopback browser first, then the newest login.

## The watch tracker

`start_watch_tracker` in `sync.py` starts a daemon thread
that calls `_watch_tick` every 2 seconds (a bare literal in `_watch_loop`).
Each tick:

1. Reads the `[anilist]` settings through `read_watch_settings`
   (`config.read_watch_settings`), so hand edits of `config.toml` apply on the next tick.
   `anilist.sync` (see [Configuration](../configuration.md))
   or an unreadable `config.toml` pauses the tracker;
   a change of that state is pushed on the `anilist` event topic.
   Percentages outside `(0, 100]` fall back to
   `DEFAULT_POSITION_PERCENT` (50.0) and `DEFAULT_PLAYED_PERCENT` (25.0).
2. Takes a playback snapshot (`playback_snapshot`):
   the Syncplay current item and playhead,
   overridden by mpv's `pause`, `path`, `duration` and position when mpv is connected.
3. Identifies the source by its base name,
   so mpv's full path and Syncplay's relative item count as the same file.
   An `http` or `https` link is identified by its whole URL (`_source_identity`),
   as many links end alike:
   all links to X posts with a video end in `/video/1`,
   and many direct links in `/download`.
   A new source resets the accumulated played time.
   While paused or stopped no time accumulates.
   Each tick adds the monotonic wall-clock time since the previous tick,
   at most 5 seconds (`PlayedTime.MAX_STEP_S`),
   so played time is not scaled by the playback speed.
4. Checks `progress_threshold_met`, which applies `threshold_met`:
   the position is at least `position_percent` of the duration
   and the played time is at least `played_percent` of it.
   A source without a known duration or position never meets it.
5. Reads the episode with `targets.episode_of`,
   which is `None` for special episodes (`parse.is_special`),
   and calls `try_update_progress` once per enabled account,
   with the browser `pick_browser` chose (`_sync_session_keys`)
   and the length mpv itself reports for the source as `video_length` (`_mpv_video_length`).
   Without one, as for some live streams, it is `None`:
   the duration of the snapshot is then Syncplay's estimate, a minute past the position.

`try_update_progress` reads the episode again after it has matched the series.
When it differs, the reading changed in between, for example as the file name of a link arrived,
and the update is skipped as `reading_changed` without being remembered,
so the next tick starts from the new reading.

The snapshot, the played time (`PlayedTime`) and the rule (`threshold_met`)
live in `playback_progress.py`,
shared with the played rule of the sub-playlists;
`sync.py` keeps the AniList settings, the episode lookup and the reporting.

For a video link, `try_update_progress` compares that length
with the episode length of the target media (`details.episode_length`)
before it looks at the list, so before the rewatch prompt as well.
Below `MIN_LINK_LENGTH_RATIO` (0.5) of it, the episode is skipped as `too_short`
and remembered as handled.
Without a length from mpv or on AniList the update goes ahead.
When the details cannot be fetched the episode stays pending,
and `episode_length` asks AniList again after `LENGTH_RETRY_S` (60 s) at the earliest.
Files and "Mark ep N watched" are not checked.

`_reported` remembers, per AniList user and source (the base name of a file, the URL of a link),
the highest episode already handled,
so each episode is handled once per backend run.
It is cleared when a mapping, the file name rules, the series titles,
the link title settings or the trusted domains change,
and when the [file name of a direct link](media.md#file-names-of-direct-links)
is found or changes
(`forget_reported`),
and per user by the cache flush.
Outcomes that may change later
(AniList rate limited or unreachable,
an unknown match or episode length because AniList could not be asked)
are not remembered, so a later tick retries them.

## Write rules

`try_update_progress` in `sync.py` writes progress only when all of these hold:

- The source resolves to a progress target (see "Title resolution" below).
  An unmatched source is remembered as handled.
- The video of a link is not much shorter than an episode (`too_short`, see above).
- If the target episode is 1 and the list entry is `COMPLETED`,
  no progress is written:
  the account's browsers get an `anilist_rewatch_prompt` notification instead.
- The list progress is below the episode (`already_at_or_past` otherwise)
  and is exactly the previous episode (`not_next_episode` otherwise).
- The episode is not beyond the show's episode count (`episode_beyond_total`).

The list entry is read from the per-entry cache first,
then once more from AniList right before the write,
and the progress checks are repeated against that fresh entry.
The keys to write besides `progress` come from `list_update.plan_list_update`,
which the manual "Mark ep N watched" route (`POST /api/anilist/mark_watched`) uses as well:

- `PLANNING`, `PAUSED` or no entry become `CURRENT`;
  a `COMPLETED` entry below its last episode becomes `CURRENT`.
  Other statuses, such as `DROPPED`, are kept,
  except that episode 1 on an entry at progress 0 always becomes `CURRENT`.
- Episode 1 on an entry at progress 0 that is not being rewatched
  sets `startedAt` to the host's local date.
- The last episode sets `COMPLETED`.
  It also sets `completedAt`,
  unless the entry is being rewatched (`REPEATING`), which increments `repeat` instead.
- Dates are the host's local calendar date and overwrite AniList's.

When the list entry did not know the episode count
but the saved media does and the episode is the last one,
a second write completes the show.
The saved entry is patched into the caches,
the `CURRENT` list cache of the account is dropped,
and an `anilist_progress` notification and a room log line announce the write.
Completing a show the account has not scored sets `needsScore` on the toast
(`_progress_toast`);
the frontend offers "Score" on every completion,
as it checks `needsScore` or `completed`
(`frontend/src/lib/player/use-anilist-sync.tsx`).

The manual route differs from the tracker in a few ways:
it ignores `anilist.sync` and the per-account switch;
episode 1 on an entry with progress or a `COMPLETED` entry asks the browser for a choice
(`keep_dates`, `restart`, and `rewatch` for completed entries;
`list_update.needs_choice` and `choices_for`);
and rewatching a completed movie takes two writes
(`plan_list_writes`: `REPEATING` at progress 0, then the final write),
so AniList records the rewatch as an activity and both dates stay.

## Title resolution

Every consumer that pairs a playlist source with AniList
(the watch tracker, playlist rows through `POST /api/anilist/match_batch`,
"Mark ep N watched", next-episode lookups)
goes through `targets.py`:

1. The series key: `targets.series_query(source)`, that is `overrides.series_key`,
   the aniparse series title of the file name as the playlist shows it
   (`parse.full_series_title`, called by `catalog._aniparse_title`):
   with the year appended as `(YYYY)` when aniparse read one,
   and ` S<n>` for seasons from 2 on unless the title already ends in one.
   A season marker the regex reading below finds, such as `S2` or `S02E05`,
   stands in when aniparse reads no season.
   When aniparse finds no title or is not installed,
   `catalog._strip_release_noise` reads one with regexes instead:
   it drops the extension, bracketed and parenthesised tags,
   episode markers such as `E05`, `05v2` or a bare `05`,
   and a fixed list of codec, resolution and language tags
   (such as `1080p`, `x265`, `web-dl`, `engsub` and the German `gersub` or `gerjapdub`).
   For a link to a video site (`targets.is_video_link`),
   the key is read from its looked-up title, and there is none while the title is not known.
   A title is a name and no path (`is_name`),
   so a slash, a `%` or a dot in it separates nothing.
   Digits or a range right before a final ellipsis are dropped (`parse.link_name`),
   as yt-dlp may have cut the title inside the episode number.
   Which links are video links does not depend on whether titles are looked up,
   see [URL titles](media.md#url-titles).
2. The manual mapping of that key, if any (`overrides.get_override`).
   `targets.mapping_key` answers the key together with the scope of a link,
   the channel or video that its mapping applies to,
   so that a link never reads the mapping of a file.
3. Otherwise the automatic resolution, `resolve._resolve`.
   Links to video sites skip it and stay unmatched without a mapping.
4. The episode, from `targets.episode_of`:
   the episode the playlist shows (`parse.episode_number`),
   and only without aniparse installed a rough regex reading of the file name.
   A video link has the episode of its title (`targets.link_episode`),
   but none unless it is mapped to a media id.
   So a name aniparse reads no episode from, such as a range like `05-06`,
   writes no progress.
5. The progress target: the series match and episode passed through the
   anime-relations redirect once (`targets.progress_target`).
   When the redirect fails, there is no target,
   since the un-redirected show could be the wrong one to write to.

There is no cache of per-source results;
each step caches on its own.

`resolve._resolve(title)` answers from local knowledge first (`_known_result`):

1. a manual mapping of the title itself;
2. the in-memory cache `_cache`, keyed by the folded title;
3. a confident match in the local catalog (`catalog.try_match`, see below),
   cached like an AniList answer;
4. a remembered miss in the catalog,
   answered with the catalog's weak guess if it has one, else the search page URL.

Only then it asks AniList's GraphQL search,
one query variant after another (`_query_variants`:
season phrases such as "Season 2" for later seasons,
diacritics folded, brackets and punctuation dropped, joined words split,
the title without its last word, the part before a colon),
and picks a result with `_pick_media`:
a result whose title key matches the wanted one (mode `exact`),
the only result (`single`),
an exact folded title, a title with the wanted season marker,
a unique containment or token subset,
or the top hit when it is a season-1 entry covering every query token.
A pick is stored in the catalog with score 100 and cached.
When no variant gives a unique pick,
the miss is stored in the catalog and the answer is the catalog's weak guess,
or the AniList search page.
When AniList could not be asked (rate limit, transport error),
nothing is cached and the answer is the weak guess
or a placeholder with mode `rate_limited` or `unavailable`,
which the frontend retries after `retryAfter`.

`resolve.resolve_many` does the same for many titles at once:
each round batches the next query variant of every unresolved title into one GraphQL request,
within `RESOLVE_MANY_BUDGET_S` (2.0 s) of waiting for AniList;
titles still unasked come back deferred.
Concurrent lookups of the same title wait for the first one instead of asking twice.
`POST /api/anilist/match_batch` accepts at most `MATCH_BATCH_MAX` (1000) sources,
each at most `targets.MAX_SOURCE_LENGTH` (1000) characters;
the frontend splits larger lookups into batches of that size.
The playlist's lookup (`use-anilist-row-info.ts`) covers the room's playlist
and every sub-playlist the frontend holds, not only the shown tab,
and keeps the info of rows that left, up to 1000 sources,
so that a tab switched back shows titles and covers at once.

### The catalog

`catalog.py` keeps `anilist_catalog.json` in the cache directory:
every media entry the backend has seen (titles, romaji, english and native names,
synonyms, cover, episode count),
a title map from folded queries to media ids,
and the misses.
Entries come from successful searches,
from media fetched for covers,
and from the account's whole list when it reloads its lists (see "Cache flush").
Catalog entries never expire.
Their titles and synonyms also serve as derived series titles
for the file name parser (see [Media internals](media.md#parse-pipeline)).

`try_match(query)` looks in three places:

1. The title key (`title_key`): folded series words without spaces,
   the season (1 when unmarked) and the part.
   A query naming a video file (`browser.is_video_filename`) is keyed by its series title,
   any other query whole,
   as aniparse would read a trailing number of a title such as `Steins;Gate 0` as an episode.
   A unique catalog entry with a title or synonym of the same key
   is a match (mode `catalog_key`);
   a query without a part matches part 1 or no part.
2. The title map, for a folded query bound within `_TITLE_MAP_TTL` (180 days),
   with a guard against answering a season-2-or-later query with a season-1 entry
   (mode `catalog_map`).
3. A rapidfuzz `WRatio` match of the query's series words
   against the series words of the catalog titles of the wanted season and part.
   Pairs whose lengths differ by a factor of `_PARTIAL_LENGTH_RATIO` (1.5) or more are skipped,
   because `WRatio` would score them by a substring.
   A score below `FUZZ_MIN` (88) is no match.
   A score from `FUZZ_MIN` up to below `FUZZ_STRONG` (94) is a weak guess
   (mode `catalog_weak`):
   `resolve` asks AniList's search first
   and falls back to the guess only when the search cannot settle the title.
   A score of `FUZZ_STRONG` or more is a confident match (mode `catalog_fuzz`)
   and is added to the title map.

### Manual mappings and unmatching

`overrides.py` keeps the mappings chosen in "Fix AniList match"
in `anilist_overrides.json` in the data directory, apart from the catalog,
since they are user data and the catalog is a cache.
A mapping binds a folded series key to one media id (mode `manual`),
or to nothing, which marks the key as explicitly unmatched (mode `unmatched`).
The mapping of a link to a video site is stored under `<scope>/<folded key>`,
with the scope of its [`LinkInfo`](media.md#url-titles).
A folded key has neither a colon nor a slash, so it never equals the key of a link.
Setting or clearing a mapping notifies the `anilist` event topic,
for a link also `playlist` and `subplaylists`, whose display fields depend on it,
and forgets the handled episodes (`sync.forget_reported`),
so the playing episode can sync to the new match.

The routes are in `mapping.py`.
`GET /api/anilist/mapping` answers `link` next to the mapping:
`null` for a file and `{"channel": <name or null>}` for a video link,
where a `null` channel means that the mapping applies to this video only.
`POST /api/anilist/match_batch` answers no `names` for a matched link without an episode,
so that its row keeps the title of the video.
`GET /api/anilist/search` searches AniList by text or id
(`PER_PAGE` 24 results, at most `MAX_PAGE` 50 pages,
queries up to `MAX_QUERY_LENGTH` 200 characters),
cached for `mapping.CACHE_TTL_S` (10 minutes, `CACHE_MAX_ENTRIES` 256).
Search results and mapped media are never added to the catalog:
the catalog feeds fuzzy matching,
so loosely related entries would change the automatic matches of unrelated titles.

### Anime-relations redirection

`relations.py` downloads
[erengy/anime-relations](https://github.com/erengy/anime-relations)
and keeps it as `anime-relations.txt` in the cache directory
for `CACHE_TTL` (1 week).
A failed download falls back to a stale file
and is not retried for `_RETRY_AFTER_FAILURE_S` (300 s)
while no rules are loaded.
The cache flush forces a new download.

`redirect(media_id, episode)` maps a continuously numbered episode
to the entry and episode it belongs to:
a rule whose source is the media id moves the episode to the destination entry,
and a rule whose destination is the media id maps a continuous number
left on that entry to its local number.
Rules ending in `!` also add an identity rule for their destination range,
and an open range such as `13-?` stays open.

## Lists and their caches

Three caches hold the account's list entries.
The first two are patched with every entry a write returns,
the third is dropped after every progress write:

- `user_lists.py` holds one `MediaListCollection` per user,
  the source of the playlist's list status (`POST /api/anilist/list_status`,
  at most `LIST_STATUS_MAX_IDS` 500 media ids).
  It is fetched again when older than `MAX_AGE_S` (300 s),
  `FRESH_MAX_AGE_S` (10 s) when the frontend asks for fresh data,
  and `PREPARE_MAX_AGE_S` (60 s) when `media/warmup.py` refreshes it
  for the next playlist item.
  A failed fetch is not retried within `FAILURE_RETRY_S` (5 s),
  never empties the cache
  and never reports a show as not on the list.
  Concurrent callers for one user share one fetch.
- `sync.py` caches single `MediaList` entries per user and media id for `_LIST_TTL` (6 hours),
  used by the write rules.
  Entries not on the list are cached too; failed lookups are not.
- `resolve.py` caches each user's `CURRENT` list for `_WATCHING_LIST_TTL` (60 s)
  for the add sheet's "AniList Progress" tab.

## Cache lifetimes

| Cache | Constant | Lifetime |
|-------|----------|----------|
| Resolved titles, in memory (`resolve.py`) | `TTL_SUCCESS` | 6 hours |
| Titles without a unique match, in memory (`resolve.py`) | `TTL_SEARCH` | 30 minutes |
| Title map in the catalog (`catalog.py`) | `_TITLE_MAP_TTL` | 180 days |
| Misses in the catalog (`catalog.py`) | `_MISS_TTL` | 1 day |
| Anime-relations rules (`relations.py`) | `CACHE_TTL` | 1 week |
| Single list entries (`sync.py`) | `_LIST_TTL` | 6 hours |
| List collections (`user_lists.py`) | `MAX_AGE_S` | 300 s |
| `CURRENT` lists (`resolve.py`) | `_WATCHING_LIST_TTL` | 60 s |
| Media details for the info panel and the length check of links (`details.py`) | `CACHE_TTL_S` | 6 hours, at most until the next episode airs, at least `CACHE_MIN_TTL_S` (60 s) |
| Failed fetches of an episode length (`details.py`) | `LENGTH_RETRY_S` | 60 s |
| "Fix AniList match" search results (`mapping.py`) | `CACHE_TTL_S` | 10 minutes |

The in-memory resolve cache holds at most `_CACHE_MAX` (1024) titles,
the details and search caches `CACHE_MAX_ENTRIES` (256) entries each.
`resolve.py` also defines `TTL_ERROR` (45 s), which nothing uses.

## Rate limiting

All AniList requests from `resolve.py`, `sync.py` and `mapping.py`
pass one token bucket in `resolve.py`:
`_RATE_DEFAULT_LIMIT` (30 requests per minute, AniList's degraded limit)
until AniList's `X-RateLimit-Limit` header says otherwise,
with bursts of up to `_RATE_BURST` (10).
`X-RateLimit-Remaining` clamps the bucket,
since AniList counts every request from the host.
A 429 pauses all callers for its `Retry-After`
(`_RATE_DEFAULT_BACKOFF`, 60 s, without one,
clamped to 15 s to 15 minutes in `_note_rate_limit`).
A caller waits at most `_RATE_DEFAULT_MAX_WAIT` (10 s) for a slot,
a batch lookup only for what is left of `RESOLVE_MANY_BUDGET_S`,
before it gives up and the answer says AniList is unavailable or rate limited.

## Cache flush

"Reload AniList lists" in the AniList settings tab calls
`POST /api/anilist/cache/flush` for the browser's account.
It drops that user's single list entries and handled episodes,
every remembered miss and the in-memory resolve cache (`resolve.forget_misses`),
downloads the anime-relations rules again,
and ingests the account's whole `MediaListCollection` into the catalog
(`catalog.ingest_user_lists`),
seeding the list caches from it when the fetch succeeded.

## Scores

`scores.py` knows AniList's score formats
(`POINT_100`, `POINT_10_DECIMAL`, `POINT_10`, `POINT_5`, `POINT_3`);
an unknown format counts as `POINT_100`.
Scores travel in the account's own format end to end:
`SaveMediaListEntry(score:)` stores the value in that format,
and every query of `MediaList.score` names it in the `format` argument,
because AniList may answer in another scale without it (70 for a 7).
`validate_score` accepts 0 up to the format's maximum,
with one decimal for `POINT_10_DECIMAL` and none otherwise;
0 means "no score".

`GET /api/anilist/score` and `POST /api/anilist/score` read the account's format
fresh from AniList's `Viewer` and store it in the sessions of all browsers of the account.
A `POST` whose `scoreFormat` differs from the fresh format is refused
(`409 score_format_changed`),
so a score is never stored in another scale.

## Notifications

AniList progress (`anilist_progress`) and rewatch prompts (`anilist_rewatch_prompt`)
are published to the notification log in `backend/konkikai/web/notifications.py`
for the account's browsers,
kept for `ANILIST_TTL_S` (24 hours)
and persisted as `notifications.json` in the state directory.
Progress notifications also reach browsers logged in to no account (`hint_unbound`),
and a manual mark excludes the browser that made it, which shows its own toast.
The log keeps at most `MAX_ENTRIES` (500) persisted and 500 in-memory entries.
The `notifications` event topic that announces new entries is described in
[Architecture](architecture.md).
