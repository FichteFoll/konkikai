# The playlist

The playlist is the room's shared Syncplay playlist.
Every change you make in konkikai is sent to the Syncplay server,
and every member of the room sees it,
including people using the official Syncplay client.
Changes made by others show up in konkikai as they arrive.
Picking a row to play switches the whole room to it.
How the room keeps everyone in sync is described in [Rooms and sync](rooms.md).

The playlist sits in the right-hand column of the host UI and the wide remote UI,
inline below the other panels in the narrow host UI,
and in a full-screen sheet in the narrow remote UI
(see [The interface](interface.md)).
Adding entries is described in [Adding media](adding-media.md).

## Entries and file names

An entry is a single line of text:
usually a file name, sometimes a full path or a URL.
Syncplay shares file names rather than paths,
so konkikai looks each name up in its media directories
(Settings, Library, see [Configuration](configuration.md))
and plays the file it finds there.
An absolute path to an existing file plays as it is.

The playlist does not hold the same entry twice.
Local files count as the same entry when their file names match,
whatever their directories;
URLs only when they are identical.
Adding an entry that is already listed is refused with "Already in playlist".

## Rows

Each row shows the title and episode number parsed from the file name
(see [File names](file-names.md)),
or the matched AniList title in your chosen title language
(see [AniList](anilist.md)),
and below it the rest of the parsed details and the duration once it is known.
A row added from this page shows its file name without an episode number
until the backend has sent the updated playlist,
and always does when aniparse is not installed.
A link to a video site shows the title of the video once konkikai has looked it up
(see [`[media]`](configuration.md#media)),
and until then a placeholder such as "YouTube video".
A direct link on a trusted domain shows the title and episode of the file its server names,
and those read from its URL until that name is known
(see [Direct links](file-names.md#direct-links)).
Hovering the subtitle line shows the raw entry.
A special episode shows its kind, such as `NCOP` or `SP 1`,
in the second line instead of an episode number.
An OVA, OAD or ONA episode,
or a tagged episode such as `03 (NCOP)`,
keeps its episode number and shows the type or tag in the second line
(see [File names](file-names.md#special-episodes)).
An `http` or `https` URL shows its host with a link icon at the start of the second line,
followed for a video site by the name of the channel once it is known.
All rows have the same height and sit in a list separated by thin lines.
Title, episode number and [badges](#badges) share one line where they fit.
Otherwise the badges move to the second line, after the host of a URL,
and a title that is still too long wraps onto it,
with the episode number at the end of the first line and the badges at the end of the second.
A wrapped title takes the place of the episode title, the channel or other text in the second line,
which then shows when hovering the title,
as does a title that is cut off even on two lines.
The host of a URL stays visible, before the badges.
The playing row is highlighted
and shows a playing glyph in place of its drag handle,
which stands still while playback is paused.
Rows above the playing one have a dimmed title, cover and [AniList status colour](#anilist-colours).
When the show is matched on AniList,
its cover is shown in a strip at the right end of the row,
fading out towards the edge.

An episode number with a warning sign
means that the episodes of this show are out of order in the playlist,
for example episode 5 listed before episode 4.
Titles of network entries are purple,
except for links to video sites such as YouTube or Vimeo,
also when their title is not looked up.

### Badges

- **missing**:
  the file is not found in the media directories.
  Playing it opens the download picker,
  which also opens by itself whenever the room switches to a missing entry,
  whoever switched.
  See [Downloads](downloads.md).
- **partial**:
  the file is an unfinished download.
  Playing it resumes the download,
  and with SFTP set up the row menu offers "Resume download".
- **untrusted**:
  the entry is a URL on a domain that is not trusted.
  It opens only when it is picked in konkikai,
  not when the room switches to it,
  and playback does not advance to it at the end of a file.
  See trusted domains in [Rooms and sync](rooms.md).
- **layers icon**, only in the room's playlist:
  the entry is also in a [sub-playlist](#sub-playlists).
  Hovering or tapping the icon lists the names of all of them,
  with "(played)" after those that hold the entry only in their [played section](#the-played-section).
  The icon is fainter when that applies to all of them.

URLs and marker lines never count as missing.
konkikai checks the files again every 30 seconds,
whenever the page becomes visible,
and when the playing entry changes,
so a file that was copied in by hand loses its badge on its own.

### AniList colours

While you are logged in to AniList,
the episode number of each matched row is coloured after your AniList list,
and the drag handle shows the show's list status.
The playing row shows its glyph there instead, so only its tooltips tell the status.
Hover over the episode number to see your progress and the list status behind the colour,
for example "AniList: 3/12 (CURRENT)".
The handle and the title show the list status too, unless it is Watching.
The playlist help (see [Help](#help)) shows the same legend.

Episode numbers, for shows on your list:

- **red**: not watched yet, but above the current item, so it was skipped.
- **yellow**: playing the queue up to here misses episodes you have not watched yet.
- **green**: the next episode for AniList.
- **blue**: already watched, and queued after the current item.
- plain: nothing to point out,
  for example an episode you have already watched above the current item.

The current row is green when it is the next episode for AniList,
yellow when it would skip unwatched episodes,
and plain once AniList counts it as watched.

Drag handles, for the status of the show:

- **red**: Dropped.
- **orange**: not on your list.
- **yellow**: Completed.
- **blue**: Paused or Planning.
- plain: Watching or Rewatching.

How matching works and how to fix a wrong match is described in [AniList](anilist.md).

## Markers and sections

Lines that start with 10 or more hyphens are markers.
konkikai shows them as dividers instead of entries,
and other Syncplay clients show them as plain lines.

- A plain marker, such as `--------------------`, is a **separator**.
- A marker with a name in square brackets, such as `-----[Friday]-----`,
  starts a **section**,
  which konkikai calls a group.
  The rows of a section are indented below its name.
- A section ends at its closing marker, such as `-----[/Friday]-----`,
  or at the next marker of any kind.
  konkikai does not draw the closing marker.

The backend adds a closing marker to every section that ends implicitly,
and renames closing markers after the section they close,
so sections keep their rows while rows move around.
Markers that konkikai writes get a different number of hyphens each,
because the playlist refuses duplicate lines
and some Syncplay clients treat markers with as many hyphens as duplicates.

Working with sections:

- **Add a marker**:
  "Add marker below" in a row's menu asks for a name.
  With a name it adds an empty section, without one a plain separator.
  Below a row inside a section, the marker goes below the whole section,
  since it would split the section otherwise.
- **Group rows**:
  select rows (see [Selection](#selection)) and choose "Group" in the header.
  The selected rows move together into a new section with the name you enter,
  at the position of the first selected row.
  Selected markers stay where they are.
- **Collapse**:
  click a section's name to collapse or expand it.
  The number next to the name counts its rows that match the filter.
  The playing row stays visible inside a collapsed section.
  Collapsed sections are remembered per browser.
- **Rename**:
  "Rename group" in the section marker's menu
  changes the name in its start and closing marker.
- **Remove**:
  removing a section marker also removes its closing marker.
  When the section still has rows, konkikai asks first:
  "Remove all" removes the rows too,
  "Markers only" keeps them in the playlist outside of any section.

## Next and Queue

"Next" moves rows right after the playing row,
so they play once it ends.

The rows between two markers form a region,
and playback stops at the end of the playing row's region
(see [End of a file](#end-of-a-file)).
For rows outside of that region, "Next" becomes "Queue":
they move to the end of the playing row's region,
in front of the marker that ends it.
Swipe labels, the row menu, the selection header and the add sheet
all show "Queue" instead of "Next" when this applies.
Entries of a sub-playlist are queued by default, with or without markers
(see [Actions in a sub-playlist](#actions-in-a-sub-playlist)).

The "Up next" tab of the info panel lists the rows that will play one after another
and why playback will stop after them
(see [Playback](playback.md)).

## End of a file

When the playing file ends,
konkikai opens the next row paused at 0:00
and moves the room to it,
so everyone starts the next episode together.
It does not advance:

- to a marker:
  separators and sections end the run, with "End of section (separator)",
- past the end of the playlist, with "End of playlist",
- to a URL on an untrusted domain.

These messages appear in the room log and on mpv's on-screen display.

## Playing a row

Double-click or double-tap a row to play it.
A single tap does nothing,
so scrolling or tapping by accident never switches the room.
Markers do not play.

## Selection

Multi-select acts on several rows at once.

- On touch,
  long-press a row's grip to start it,
  then tap rows to add or remove them.
  Long-press a row to select every row from the last selected one through it.
- With a mouse,
  Shift+click a row to start it,
  then Shift+click to select ranges
  and click to add or remove single rows.

Rows hidden by the filter or a collapsed section are never selected.
While selecting, the header shows the number of selected rows
and offers "Next" or "Queue", "Group" and "Delete".
Delete asks first when several rows are selected.
While the room has sub-playlists, it also offers "Move or copy",
whose menu has "Move to ..." and "Copy to ..." as in the row menu,
and, when a sub-playlist also holds a selected entry, "Remove everywhere"
(see [Sub-playlists](#sub-playlists)).
A right-click on a selected row opens a menu with the same actions at the pointer.
The X in the header, deselecting the last row,
a tap or click outside the playlist, or Escape leaves multi-select.

## Drag and drop

Drag a row by its grip on the left to move it.
A dashed line marks where it came from, so you can drop it back there;
while the gap is open there, a dashed box fills it.
and the list scrolls when you drag near its top or bottom edge.

- Dragging a section's marker moves the section with all its rows.
- Dragging a selected grip moves the whole selection.
- Dropping on a section's name appends the dragged rows to that section,
  also when it is collapsed.
- Separators and sections, or selections that contain them,
  only drop between sections, never inside one.
- Moving rows into or out of a section keeps the other sections intact:
  konkikai adds the closing markers that are needed.
- To cancel, drop on "Drop here to cancel" at the bottom of the list,
  or press Escape.

### Dropping files from your computer

Dragging files from a file manager onto the playlist
outlines the playlist and opens a gap where the files will go.
Dropping inserts their file names there.

> [!NOTE]
> Only the names are added, the files are not uploaded,
> so they must be in the media directories of the machine running konkikai.

## Swipes

On touch screens, swiping a row left or right runs an action.
By default a left swipe removes the row,
and a right swipe plays it next (or queues it).
Each direction can be set under Settings, This device:

- "Play next / queue"
- "Select": selects or deselects the row
- "Remove"
- "Play now"
- "Open AniList": opens the show on AniList, on matched rows only
- "Add next episode": adds the episode after the row's episode
- "Nothing"

On a selected row, "Play next / queue" and "Remove" act on the whole selection,
and every selected row slides along.
Actions that do not apply to a row,
such as "Play now" on a marker or "Open AniList" on a row without a match,
do not slide it.

## Removing and undo

After a removal, a toast offers "Undo",
which puts the rows back where they were.
Editing an entry to an empty line removes it as well.

## Sub-playlists

Sub-playlists are extra playlists next to the room's playlist.
They are repositories:
collect episodes per theme, show or person,
and pull entries from them into the room's playlist.
Only the room's playlist plays;
a sub-playlist never starts anything by itself.
Other room members using the official Syncplay client see nothing of them
(see [Sub-playlists and hidden rooms](rooms.md#sub-playlists-and-hidden-rooms)).

### The tab row

While the room has at least one sub-playlist,
a tab row sits above the playlist header,
in the host UI and the remote UI.
In the narrow remote UI it is in the header of the playlist sheet.

- The first tab is the room's playlist, labelled "Main" with a house icon
  and set apart from the sub-playlists by a divider.
  Hovering it shows the room name.
- The sub-playlists follow in their shared order,
  and a "+" button ends the row.
  The row scrolls sideways when it is too long,
  also with the mouse wheel,
  and an edge that hides more tabs fades out,
  or lights up in the dark theme.
  Tabs show no counts.
- A new visit opens on the "Main" tab.
  A reload keeps the selected tab, but only in the same browser tab.
  When its sub-playlist is gone, the "Main" tab shows instead.
- A sub-playlist that is still connecting shows a spinner in place of its rows.

Without sub-playlists there is no tab row,
and the playlist header has a "New sub-playlist" button that creates the first one.
The "+" button and "New sub-playlist" are disabled with a tooltip
when the room name is too long
("Sub-playlists need a room name of at most `<n>` characters").

### Managing sub-playlists

- **Create**:
  "+" or "New sub-playlist" asks for a name of 1 to 60 characters on one line.
  A name must not start with 10 hyphens.
- **Rename**, **Move left**, **Move right**:
  in the tab's menu, which opens with a right click or a long press.
  Moving changes the order for everyone in the room.
- **Reorder by drag and drop**:
  drag a sub-playlist tab along the row with the mouse;
  by touch, hold it first, then move it.
  Lifting a held tab without moving it opens its menu instead.
  The "Main" tab stays first.
- **Clear played**:
  in the tab's menu, removes the played section (see below) with its markers.
  Played entries stay until you do this.
- **Delete**:
  in the tab's menu, asks first when the sub-playlist is not empty.
  A toast offers "Undo",
  which brings back its name, position and entries.

Everyone in the room sees created, renamed, moved and deleted sub-playlists.
The room log records them (see [Rooms and sync](rooms.md#messages-on-the-osd-and-in-the-room-log)).

### Queued entries

A sub-playlist row whose entry is in the room's playlist
at or after the playing row, the playing row included,
is greyed out and shows an "in room" marker.
Removing the copy from the room's playlist before it was played
returns the row to normal.
A row whose entry sits above the playing row,
for example because it was skipped, shows the normal state.

Entries are the same by the rule of [Entries and file names](#entries-and-file-names).
Sub-playlists do not check for duplicates when you add:
the same entry may be in several of them.

### The played section

An entry counts as played
when the room switches away from it
after the playing item reached the played rule:
the position is at least a percentage of the length
and at least a second percentage of the length was really played.
The rule is shared by the room and defaults to 50 and 25 percent.
It is independent of the AniList settings
and applies whether or not anyone is logged in to AniList.
The host UI sets it under Settings, Room
(see [The interface](interface.md#settings)).

Then the entry moves from its sub-playlist
into a section named `played` at the top of that sub-playlist.
New played entries go to the end of the section.
The section is collapsed by default, like any section (see [Markers and sections](#markers-and-sections)),
and its rows are dimmed like the rows above the playing one in the room's playlist.
Every konkikai whose own mpv met the rule may do the move,
one after the other, so that it happens once;
the room log shows `Moved '<file>' to the played section of '<name>'`.
The entry is moved wherever it is found outside the played section,
in every sub-playlist.

### AniList colours

Rows of a sub-playlist get their AniList colours and out-of-order warnings
(see [AniList colours](#anilist-colours))
against one combined sequence:
first the rows of the played section that are not in the room's playlist,
then the room's playlist, with its playing row as the pivot,
then the other rows of the sub-playlist.
A row whose entry is in the room's playlist takes the position of that copy.

For example, a sub-playlist holds episodes 1 to 4 of a show.
Episode 1 is in its played section,
episode 3 is queued in the room's playlist,
and episodes 2 and 4 are still in the sub-playlist.
The sequence reads 1, 3, 2, 4,
so episodes 3 and 2 both get the warning for being out of order.

### Actions in a sub-playlist

The row menu, swipes, selection header and add sheet
offer these actions on sub-playlist rows:

- "Queue" copies the entry into the room's playlist,
  to the end of the playing row's region,
  which is the end of the playlist when no marker follows (see [Next and Queue](#next-and-queue)).
  The swipe "Play next / queue", the selection header and the add sheet always queue.
  The original stays in the sub-playlist, now queued.
  An entry that is already in the room's playlist at or after the playing row
  is moved there instead of being added a second time.
- "Play next" copies the entry right after the playing row instead.
- "Play now" copies the entry after the playing row and plays it.
  The row menu does not offer it, only the popup below
  and the swipe of that name, when set (see [Swipes](#swipes)).
- Double-clicking or double-tapping a row opens a popup below the pointer
  with "Queue", "Play next" and "Play now".
  The up and down arrow keys move between them and Enter chooses one.
  Escape or a click outside closes it without a change.
- "Move to ..." moves the entry to another sub-playlist,
  "Copy to ..." copies it there and keeps it here.
  It is added there only when the target lacks it.
- "Remove" removes the entry from the sub-playlist only.

Missing and partial badges, and the download entries of the row menu,
work as in the room's playlist (see [Badges](#badges) and [Downloads](downloads.md)).
The download picker opens by itself only for the room's current item.
Rows of a sub-playlist have no playing highlight and glyph.

An edit shows at once.
When it fails, for example because the sub-playlist was deleted meanwhile,
a toast says why and the list goes back to what the room holds.

### Moving entries back and removing them

While sub-playlists exist,
the room's playlist offers more:

- "Move to ..." in the row menu and under the selection header's "Move or copy"
  sends entries back into a sub-playlist:
  they leave the room's playlist and are added there when the target lacks them.
- "Copy to ..." adds them to a sub-playlist that lacks them
  and keeps them in the room's playlist.
- "Remove everywhere" removes the entry
  from the room's playlist and from every sub-playlist that holds it,
  the played sections included.
  Its "Undo" toast restores all of them at their former positions.
- A plain "Remove" in the room's playlist never touches sub-playlists.

### Moving and copying groups

A group's row menu offers "Move to ..." and "Copy to ..." as well,
in the room's playlist and in sub-playlists,
and a group in the selection is taken along with its rows.
The group arrives at the end of the target with its name;
entries the target already holds stay where they are there
and are left out of the arriving group.
Dragging a group onto a sub-playlist's tab moves it the same way.
The played section of a sub-playlist cannot be moved or copied as a whole,
only its entries.

### Drag and drop on tabs

Dropping rows on a tab appends them to that list:

- from a sub-playlist onto the "Main" tab, a copy,
- from one sub-playlist onto another, a move,
- from the "Main" tab onto a sub-playlist, a move back,
  as with "Move to ...".

### Adding to a sub-playlist

The add sheet adds to the selected tab
and says so: "Add to `<name>`"
(see [Adding media](adding-media.md)).

## The row menu

A right-click anywhere on a row opens its menu at the pointer.
On devices with a touch screen, so does the menu button at the right end of the row.
Without one the button is hidden, and only shows when it has the keyboard focus.
While selecting, a right-click on a selected row
opens the [actions for the selection](#selection) instead.
Some entries appear only when they apply:

- **AniList**: opens the show on AniList.
  Only when the row is matched.
- A row of icons after a magnifying glass, which look the title up on other sites,
  each in a new tab,
  with the site's name when you hover over it:
  - **IMDb** opens the title's page when it finds a unique match,
    and its search results otherwise.
  - **AniDB**, **MyAnimeList** and **KeyFrame Staff List**
    open their search results.
- **Fix AniList match**: corrects which AniList show the row belongs to.
  For a link to a video site only once its title is known,
  see [Links to videos](anilist.md#links-to-videos).
- **Mark ep N watched**: sets your AniList progress to this episode.
  Only while logged in, and not when your progress is already at this episode.
- **Score**: sets your AniList score for the show,
  while logged in and when the show is on your list.
- **Play next** or **Queue**, and **Play now**:
  play the row after the playing one (see [Next and Queue](#next-and-queue)) or right away.
  Not on the playing row.
  In a sub-playlist the entries are **Queue** and **Play next**,
  which copy the entry into the room's playlist,
  see [Actions in a sub-playlist](#actions-in-a-sub-playlist).
  These entries come first in the menu
  when neither swipe direction is set to "Play next / queue" (see [Swipes](#swipes)).
- **Add episode N+1**: adds the file of the next episode from the library below the row,
  or at the end when the row was already played.
  The icon and "at end" in the label show which of the two it is.
  An episode that is already listed is moved there instead.
- **Add episode N (AniList)** or **Add next from AniList list**:
  adds the episode after your AniList progress,
  when an AniList user name is set
  and that is neither this row's episode nor the one after it.
- **Download** or **Resume download**:
  for missing or partial files, when SFTP is set up
  (see [Downloads](downloads.md)).
- **Trust** with the domain name:
  for untrusted URLs, in the host UI only.
- **Add marker below**: see [Markers and sections](#markers-and-sections).
- **Move to ...** and **Copy to ...**:
  while the room has sub-playlists, see [Sub-playlists](#sub-playlists).
- **Edit path**: edits the raw playlist line,
  or **Rename group** on a section marker.
- **Remove**.
- **Remove everywhere**:
  in the room's playlist when a sub-playlist also holds the entry,
  see [Sub-playlists](#sub-playlists).

Marker rows only offer "Add marker below", "Edit path" or "Rename group", and "Remove",
and sections also "Move to ..." and "Copy to ...".
AniList matching, marking and scores are described in [AniList](anilist.md).

The now-playing view of the remote UI has a menu for the playing entry
with the entries about the item itself,
so without those that play, move, edit or remove a row or add a marker.

## Other gestures

- Long-press a row to copy its title and episode to the clipboard.

## Filter and jump to the current row

The search button in the header, or Ctrl+F (Cmd+F on macOS), opens the filter.
It keeps the rows whose title, episode or file name contains the text,
or any of the AniList names of the row's show
(English, Romaji and Native, whichever one the row shows),
and the header count shows the matches out of the total.
For a direct link on a trusted domain, that is the file name its server sends, once it is known
(see [Direct links](file-names.md#direct-links)).
The playing row always stays visible.
Escape or the X next to the input clears the filter and closes it.

When the playing row changes while it is on screen,
the playlist scrolls just far enough to keep it and the next rows in view.
When you have scrolled the playing row out of view,
an arrow button in the header jumps back to it.

## Help

The help button in the header, or the `?` key, opens the playlist help.
Its tabs list the gestures for touch, including the swipe actions you have set,
those for the mouse with the keyboard shortcuts, and the AniList colour legend.
It opens at the gestures that fit your device.
All keyboard shortcuts are listed in [Playback](playback.md).
