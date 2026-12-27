# File names

konkikai reads the series title and the episode number from each file name.
Both are needed to match a file to its show on AniList,
to know which episode it is,
and to find the next episode or a download of it.
When a name is read wrongly,
the file gets no AniList match or the wrong one,
progress is not tracked,
and the playlist shows no episode number.

Most names are read correctly without help.
For the others, there are two settings in the Library tab of the settings,
which only the host UI shows:
series titles, and file name rules.

> [!TIP]
> Try series titles first,
> and use name rules only for names that series titles cannot fix.

## How a name is read

konkikai reads the file name only, not the directories above it;
for a URL, the last segment of its path,
unless it is one of these links:

- A direct link on a [trusted domain](rooms.md#urls-and-trusted-domains)
  is read by the [file name its server sends](#direct-links).
- A link to a video site is read by its looked-up title, and only for a match by hand
  (see [Links to videos](anilist.md#links-to-videos)).

The name goes through these steps:

1. The [file name rules](#file-name-rules) rewrite it, in order.
2. The [aniparse](https://github.com/MeGaNeKoS/aniparse) parser reads the rewritten name,
   with your [series titles](#series-titles) as known titles.
3. When that finds no episode number,
   the name is read again with the titles and synonyms of the shows
   konkikai knows from AniList added,
   and that result is used if it has an episode number.
   So the AniList titles never change how a name with an episode number is read.

The rewritten name is used only for reading;
the file itself and its name in the playlist stay as they are.

The playlist and the rest of the UI show what this reading finds,
so the file name rules and series titles apply there too.
See [Playlist](playlist.md#rows) for what a row shows.

## Direct links

The URL of a download often does not name the file,
as in `https://files.example.org/download/8f3a`.
Its server usually does, in the `Content-Disposition` header of its answer:
that is the name a browser saves the file under.
konkikai asks the server for this name
and reads the link like a file of that name,
so the playlist shows its series and episode
and AniList matches it like a file.

- Only servers on your [trusted domains](rooms.md#urls-and-trusted-domains) are asked,
  and links to video sites never are.
  When a server redirects to another domain, such as that of a CDN,
  that domain has to be trusted as well.
- The file itself is not downloaded for this.
- User names and passwords in a URL are not sent,
  so a link that needs them keeps the name of its URL.
- Until the server has answered, and when it names no file,
  the link is read by the last segment of its URL.
  The playlist updates on its own once the name is known.
- A name is kept across restarts and asked for again after 30 days.
  When a server cannot be reached, it is asked again after 10 minutes at the earliest.

"Look up link titles" in the Library tab of the settings turns this off
(see [`[media]`](configuration.md#media)).
Links are then read by their URL again.

## Special episodes

Some files belong to a show without being one of its episodes.
konkikai reads these as special episodes:

- creditless openings and endings, previews
  and the other extras aniparse recognises, such as `NCOP` or `NCED 02`,
- `SP` and `Special` episodes, such as `SP01` or `Special 2`,
- episode 0 and fractional episodes, such as `00` or `12.5`.

The playlist shows the kind of a special episode, such as `NCED 2`, `SP 1` or `Episode 12.5`,
instead of an episode number
(see [Playlist](playlist.md#rows)).
A special episode never counts as an episode:
it writes no AniList progress
and is never picked as the next episode.

OVA, OAD and ONA files stay episodes,
as AniList lists them as shows of their own,
and the playlist shows their type next to the episode number.
An episode number with a tag, such as `03 (NCOP)` or `01 [OP Edit]`,
stays an episode too
and the playlist shows the tag.

aniparse does not recognise every special episode,
for example `Extra 01`.
A [file name rule](#file-name-rules) can rewrite such names
into a form it does recognise:

```text
s/ - Extra (\d+)/ - SP$1/
```

## Series titles

`media.series_titles` lists series names that the parser gets wrong,
for example titles that end in a number.
They tell the parser where the series title ends.
For example, the parser reads `Example Show X 15 - The Long Night v2.mkv`
as one long title without an episode.
With `Example Show X` as a series title,
it reads the series `Example Show X` and episode 15.

A series title is used when it matches the whole leading part of the name,
after a release group such as `[Group]`.
Spell it as in the file names; case does not matter.

To add a series title:

- Settings, Library, "Series titles", one title per line, or
- "Correct series title" in the "Fix AniList match" dialog,
  which the remote UI can use as well.

A title may have at most 200 characters.
Titles that differ only in case are kept once.

In `config.toml`:

```toml
[media]
series_titles = ["Example Show X"]
```

## File name rules

`media.name_rules` rewrites file names before the parser reads them,
for names that it cannot handle even with series titles.
Each rule is a substitution in the style of sed:

```text
s/pattern/replacement/flags
```

The rules are applied in order, each to the output of the previous one.

- The pattern is a [Python regular expression](https://docs.python.org/3/library/re.html#regular-expression-syntax).
- Any character other than letters, digits, whitespace and backslashes
  can replace `/` as the delimiter, so `s|a|b|` works like `s/a/b/`.
  A rule needs exactly three delimiters, also when it has no flags.
- The replacement refers to groups with `$1`, `${1}` or `${name}`,
  and to the whole match with `$0`.
  `$` takes all digits after it, so write `${1}2` for group 1 followed by a `2`.
  A referenced group must exist in the pattern;
  a group that did not take part in the match is replaced by nothing.
  Write a literal `$` as `$$`;
  any other character after `$` is an error.
- A backslash before the delimiter makes it a literal character,
  in the pattern and in the replacement.
  Other backslashes in the pattern are regular expression escapes as usual;
  other backslashes in the replacement are literal.
- The flags are `g`, which replaces every match instead of only the first,
  and `i`, which ignores case.
  Each may appear once.

The file name includes its extension, as in the example below.

### Example

```toml
[media]
name_rules = ['s/^(Example Show X) (\d+) - .*?(v\d+)?\.mkv$/$1 - $2$3.mkv/']
```

This drops the episode title from `Example Show X 15 - The Long Night v2.mkv`,
which becomes `Example Show X - 15v2.mkv`.

A rewritten name should keep a ` - ` between title and episode number,
since the parser may read a bare number after a title,
as in `Example Show X 15`, as part of the title.

Use TOML literal strings (single quotes) for rules in `config.toml`,
so that backslashes need no escaping.
A literal string cannot contain a single quote;
for a rule that needs one, use a double-quoted string and double every backslash.

The settings field checks each rule when you save it
and refuses the whole list if one is invalid.
In a hand-edited file, invalid rules are skipped with a warning in the log,
and the settings field shows the error of the first one until it is fixed.

## When changes take effect

Series titles and rules saved in the settings take effect at once:
the playlist is read again,
and the file that is playing may move to another show.
The same goes for changed trusted domains.

Hand edits of series titles and rules in `config.toml` take effect on the next start.
Hand-edited series titles are also picked up
the next time "Correct series title" adds a title,
since it reads the file first.

See [Configuration](configuration.md) for the rest of `config.toml`.
