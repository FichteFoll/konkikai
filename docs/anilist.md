# AniList

konkikai can keep your [AniList](https://anilist.co) list up to date
while you watch:
once an episode has played far enough,
it sets your progress to that episode,
moves the show to Watching or Completed
and asks for a score after the last episode.
It also matches playlist entries to AniList shows,
which colours the playlist rows
(see [the colour legend](playlist.md))
and powers the AniList tabs of the add sheet
(see [adding media](adding-media.md)).

Several people can track their own lists at the same time:
every browser logs in to its own AniList account,
and konkikai updates every account that has updates switched on.

## Logging in

Log in from the AniList menu in the header
or from Settings, AniList, "Account":

1. Press "Log in".
   konkikai opens AniList's authorization page in a new tab or window.
2. Log in on AniList if needed and authorize the app.
   AniList then shows an access token.
3. Copy the token and return to konkikai.
   If the browser lets konkikai read the clipboard,
   the token appears in the "Access token (eyJ...)" field by itself;
   otherwise paste it there.
4. Press "Confirm".

konkikai brings its own public AniList client,
so there is nothing to register or configure.
If a pop-up blocker stops the AniList page from opening,
allow pop-ups for konkikai and press "Log in" again.

The login belongs to the browser, not to the device or the person:
all tabs of a browser share it,
and another browser or device logs in on its own,
also to the same AniList account.
The room log names the AniList user of a remote browser that changed the playlist,
see [Messages on the OSD and in the room log](rooms.md#messages-on-the-osd-and-in-the-room-log).
The host keeps the access token of every login
(see [file locations](configuration.md)).
In the host UI, the login also survives restarts of the app window,
which gets new browser storage on every start.

A login has no idle timeout.
A browser is logged out when you press "Log out",
and without asking when

- the host removes the account (see [Host accounts](#host-accounts)),
- AniList rejects the token, for example after you revoked the app's access on AniList, or
- the token's expiry date has passed.

A browser logged out without asking
shows the reason until it logs in again or dismisses it:
a toast for 30 seconds with "Log in" and "Dismiss",
a red AniList button in the header,
and a note in the AniList menu and in the settings.

While logged out, the settings offer an "AniList username" field instead.
The name is kept in this browser
and used for lookups that need no login,
such as "Add next from AniList list" in the playlist row menu.

## The AniList menu

The AniList button in the header shows this browser's state
and opens a menu with a short description of the feature,
the switch "Update my list", "Log in" or "Log out",
and a link to the settings.
The button looks different per state:

- **Green icon with a faint outline**: logged in, and playback updates this account.
- **Plain**: logged in, but updates are off for this account.
- **Amber outline**: updates are off for every account,
  because "Update AniList from playback" is switched off on the host.
- **Red outline with a dot**: this browser was logged out without asking; log in again.
- **Dimmed, dashed outline**: not logged in.

Hover the button, or read its label with a screen reader,
for the state in words.

## Which accounts get progress updates

Playback progress goes to every account whose updates are on.
The host follows playback itself,
so no page has to be open or awake for that.
Three switches decide which accounts are on.

"Update AniList from playback" in Settings, AniList
switches the automatic updates on or off for every account.
Only the host UI shows it.
While it is off, the AniList button is amber
and "Update my list" cannot be changed.

"Update my list" in the AniList menu switches the updates of this browser's account:

- Switching it on in the host UI keeps the account on
  until someone switches it off.
  Logging in from the host UI switches the account on as well.
- Switching it on in the remote UI keeps the account on
  while this tab is open.
  The tab holds the account on, and its hold ends when the tab closes.
  For an account that is not logged in on the host,
  closing such a tab also undoes an "on" from the host UI,
  so the account stays on only while other tabs hold it.
  A reload, a restored tab or a backend restart re-adds the hold,
  unless someone switched the account off in the meantime.
  Logging in from the remote UI holds the account in the same way.
- Switching it off anywhere switches the account off for all of its browsers,
  including the holds of other tabs.

The menu names the devices that hold an account on ("Kept on by ...").

### Host accounts

Settings, AniList, lists every logged-in AniList account under "Accounts",
with its devices.
Only the host UI shows the list.
A dot marks a device that holds the account on,
and "(host)" marks an account that is logged in on the host.
The "on"/"off" button switches the account's updates like "Update my list" in the host UI,
and the bin button removes the account:
it deletes the stored tokens of all its devices,
which have to log in again.

## When progress is written

The host follows mpv's playback.
For each enabled account, it writes an episode to AniList
once the file has reached both parts of the progress rule:

- the playback position is at least the first share of the file's length
  (default 50 %), and
- the file has actually played for at least the second share of its length
  (default 25 %).

For a 24-minute episode, the defaults mean:
the position is past 12:00,
and the file has played for at least 6 minutes.
The played time is measured in real time while mpv is not paused,
so it does not grow faster at a higher playback speed,
and seeking ahead does not count as played time.
It starts again from zero whenever another file starts playing.

Set the shares in Settings, AniList, "Progress rule"
("Mark an episode watched at ... of its length, if at least ... was actually played").
They apply to every account,
and every device, LAN clients included, may change them.
The fields accept whole numbers from 1 to 100;
an empty field means the default.
The settings are stored in `config.toml`, see [configuration](configuration.md).

An episode is written only when its playlist row shows an episode number
(see [File names](file-names.md))
and an AniList show for it (see [Matching](#matching)),
and only when the episode is the next one in sequence:
the list's progress must be exactly one episode below it.
A show that is not on the list counts as progress 0,
so its episode 1 adds it to the list.
[Special episodes](file-names.md#special-episodes) never write progress.
konkikai writes nothing, and only logs why, when

- the list is already at or past the episode,
- the episode skips ahead (watching episode 5 at progress 3),
- the episode is beyond the number of episodes AniList knows for the show,
- the video of a [link](#links-to-videos) is shorter than half an episode of the show,
  as a clip or a preview is
  (the link is not checked when mpv or AniList knows no length), or
- no AniList show matches the file.

Use "Mark ep N watched" to set such an episode by hand.

konkikai handles each episode of a file once per account:
after it has written or skipped it,
it does not ask AniList again for that file and episode
until the backend restarts,
a match is changed in "Fix AniList match",
the series titles or file name rules change,
for example through "Correct series title",
the settings for looking up link titles or the trusted domains change,
the server of a [direct link](file-names.md#direct-links) names its file,
or the account reloads its lists.
While AniList is unreachable or rate limiting,
the episode stays pending and is retried.

### Status and dates

A progress write also sets the status and the dates the episode implies:

- A show that is Planning, Paused or not on the list becomes Watching,
  and so does a Completed show unless the episode is its last.
  Watching and Dropped shows keep their status,
  except that episode 1 of a Dropped show at progress 0
  makes it Watching with a start date.
- Episode 1 of a show without progress sets the start date.
- The last episode sets the status to Completed and the completion date.
- A show that is Rewatching stays Rewatching;
  its last episode sets it to Completed
  and counts one more rewatch, without changing the dates.

Dates are the host's local date
and overwrite whatever AniList has stored.

### Rewatch prompt

Watching episode 1 of a show that is Completed on AniList
writes nothing.
Instead, every browser of the account shows the toast
"AniList: watching ... again?" for two minutes.
"Rewatching" sets the show to Rewatching at episode 1 and keeps its dates;
a completed movie is completed again right away with one more rewatch.
Like a skipped episode, the prompt is not repeated for that file
(see [When progress is written](#when-progress-is-written)).

## Marking an episode watched

The playlist row menu offers "Mark ep N watched"
in a browser logged in to AniList,
for rows whose show and episode are known,
unless the list's progress is already at that episode.
It sets the progress to that episode,
forwards or backwards,
and adds the show to the list when it is missing.
It applies the same status and date rules as playback,
and works even while "Update AniList from playback"
or "Update my list" is off.
It always updates the account of the browser that uses it.

Marking episode 1 of a show that already has progress,
or that is Completed,
asks "Mark episode 1 watched?":

- "Keep start date": sets the progress to 1 and keeps the dates.
  A Completed, Paused or Planning show still becomes Watching.
- "Start over": sets a new start date and clears the completion date.
- "Rewatch" (Completed shows only): sets the show to Rewatching and keeps the dates.

A completed movie is not asked about:
marking it watched rewatches it.

## Matching

konkikai reads the series title, season and episode from each file name
(see [file names](file-names.md))
and looks for the AniList show in this order:

1. a match you chose in "Fix AniList match",
2. the catalog of shows konkikai already knows from AniList,
   filled from the lists of the logged-in accounts and from earlier searches,
3. a search on AniList.

A direct link on a trusted domain is matched the same way,
by the file name its server sends
(see [Direct links](file-names.md#direct-links)).
Links to video sites are only matched by hand,
see [Links to videos](#links-to-videos).

The thresholds and caches behind this are described in
[the AniList internals](internals/anilist.md).

### Fix AniList match

"Fix AniList match" in the playlist row menu shows the current match
and corrects it for all episodes of the series,
as the dialog's "All episodes of ..." line names it.
The series is identified by its title plus its season or year,
so a second season can be matched separately from the first.
A correction applies to everyone and is kept on the host.
LAN clients can use the dialog as well.

- Type a title, an AniList URL or an AniList id,
  and pick the right show from the results.
  The match is marked "manual".
- "Unmatch" marks the series as not on AniList,
  so konkikai stops matching it.
- "Reset to automatic" drops a manual match or an unmatch.

Changing a match lets the playing episode be written again
(see [When progress is written](#when-progress-is-written)).

A correction belongs to the series title that was read when it was made.
When the server of a [direct link](file-names.md#direct-links) names another series
than the URL did, a correction made before that no longer applies to the link.

When the series title itself is read wrongly from the file name,
"Correct series title" adds the right title to the series titles,
which changes how all such files are parsed.
The dialog then shows the series again under its new title,
or says that the parser still reads the file differently.
See [file names](file-names.md) for how series titles work.

#### Links to videos

konkikai never matches a link to a video site on its own,
because a title such as "Frieren Episode 5 Reaction"
does not tell a reaction from an episode.
"Fix AniList match" matches one by hand once its title has been looked up
(see [`[media]`](configuration.md#media)).

- The series and the episode are read from the title of the video,
  with the same file name rules and series titles as for files.
- The match applies to all links of the same channel whose title names the same series.
  When the channel is not known, it applies to this video only.
  "Remove match" in the dialog removes it again;
  there is no automatic match to go back to, and so no "Unmatch" either.
- Matches of links and of files are separate, also for the same series.
- A matched link with an episode number in its title behaves like a file of that episode:
  it shows the series title and the episode, "Mark ep N watched" works,
  and playing it [updates your progress](#when-progress-is-written)
  unless it is much shorter than an episode.
  Without an episode number, a trailer for example, it keeps the video's own title,
  and nothing is written to AniList.
- While the title is not available,
  for example because the lookup of titles is off, the link is not matched.

> [!NOTE]
> Match a channel only when it shows the episodes themselves.
> Every video of it that names the series and an episode counts as that episode.

### Continuous episode numbering

Some releases number the episodes of later seasons on from the first,
such as episode 17 of a second season that AniList lists separately
with episodes 1 to 12.
konkikai redirects such episodes to the AniList entry and episode they belong to,
using the community-maintained
[anime-relations](https://github.com/erengy/anime-relations) list,
which it downloads and refreshes weekly.
Progress, list colours and "Mark ep N watched" all use the redirected entry.
When the redirect cannot be determined,
konkikai writes no progress rather than updating the wrong show.

## Settings, AniList

- "Account": log in or out, see [Logging in](#logging-in).
- "Show titles": which name the playlist shows for matched shows,
  "Parsed" (the title read from the file name), "English", "Romaji" or "Native".
  It is a setting of this browser.
- "Progress rule": see [When progress is written](#when-progress-is-written).
- "Update AniList from playback" (host UI only):
  see [Which accounts get progress updates](#which-accounts-get-progress-updates).
- "Reload AniList lists" (logged in only):
  reloads this account's lists from AniList,
  forgets which episodes were already handled for it,
  retries titles that found no match before,
  and refreshes the anime-relations list.
  Use it after changing your list on the AniList website.

## Scores

"Score" in the playlist row menu opens a dialog to score a show on your list.
It uses the score format set in your AniList profile:

- 3-point: three smileys,
- 5-point: five stars,
- 10-point: buttons 1 to 10,
- 10-point decimal: buttons in steps of 0.5, plus a field for other values with one decimal,
- 100-point: a slider plus a field.

The dialog opens with the show's current score selected.
A 10-point decimal score between two buttons, such as 7.3, shows a line between them.

"Remove score" removes an existing score.
If the score format was changed on AniList meanwhile,
the dialog asks you to pick the score again.

When a progress write completes a show,
its toast offers "Score" for two minutes.

## Notifications

AniList updates are announced in every browser logged in to the account
that was updated:

- A progress write shows a toast with the show's cover for a few seconds.
- A completed show shows a toast with "Score" for two minutes.
- The rewatch prompt shows a toast with "Rewatching" for two minutes.

Browsers that are logged in to no account
get a hint about the update with "Log in",
and "Don't suggest again" to stop these hints in that browser.
The room log records every progress write as well.

The host keeps AniList announcements for 24 hours, also across restarts.
A browser that was closed or in the background
shows the ones it missed as toasts when its page is opened again.
With "Notify on AniList updates and failed downloads"
switched on in Settings, This device,
a page in the background also raises a system notification for each;
the same entries still show as toasts once the page is visible again.
System notifications need HTTPS or the loopback address;
on a LAN client, the browser must also trust the certificate
(see [LAN clients](lan-clients.md)).
