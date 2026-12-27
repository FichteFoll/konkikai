<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="media/konkikai-logo-dark.svg">
    <img alt="konkikai" src="media/konkikai-logo-light.svg" width="345">
  </picture>
</h1>

Watch anime in sync with friends, and control it from your phone.

konkikai is a [Syncplay](https://syncplay.pl) client with a web UI.
It [joins a room](docs/rooms.md) alongside any other Syncplay client,
plays the room's videos in [mpv](https://mpv.io),
manages the shared playlist
and updates your AniList progress while you watch.

Runs on Linux and Windows.
No Electron: the UI opens in the browser you already have.

<table>
  <tr>
    <td><img src="docs/images/host.webp" alt="The host UI with the room, its log and the shared playlist" width="600"></td>
    <td><img src="docs/images/remote-phone.webp" alt="The remote UI on a phone, with the current episode and the playback controls" width="220"></td>
  </tr>
  <tr>
    <td>The host UI, in the browser on the computer that runs konkikai</td>
    <td>The remote UI on a phone</td>
  </tr>
</table>

See [The interface](docs/interface.md) for all views.

## Features

- **Your phone is the remote.**
  Pause, seek and edit the playlist from any device on your network,
  and pause from the lock screen.
  The remote UI can be installed to the home screen like an app.
  [LAN clients](docs/lan-clients.md)
- **AniList is kept in sync.**
  Progress updates as you watch, for everyone who is logged in,
  and the playlist highlights your next episodes.
  [AniList](docs/anilist.md)
- **A playlist that stays organized.**
  Split it into named sections, queue episodes
  and collect backlogs in sub-playlists.
  [The playlist](docs/playlist.md)
- **Links work like files.**
  Add videos from YouTube and similar sites, with title, thumbnail and a choice of quality,
  or direct links to episodes, which count for AniList like local files.
  [Adding media](docs/adding-media.md)
- **Missing an episode? Download it.**
  Search your SFTP server and download from the UI,
  with a queue you can pause and resume.
  [Downloads](docs/downloads.md)

## Installation

### Windows

Each [GitHub Release](https://github.com/FichteFoll/konkikai/releases)
carries a portable package, `konkikai-windows-<tag>.zip`.
Unpack it and run `konkikai.exe`,
which opens konkikai in Edge or Chrome.
See [Windows](docs/windows.md) for the details and known gaps.

> [!IMPORTANT]
> mpv is not included:
> set its location under Settings, Playback, "mpv binary",
> or put `mpv.exe` next to `konkikai.exe` or on `PATH`.
> Links to video sites also need [yt-dlp](docs/windows.md#yt-dlp).

### Linux

There is no package yet;
konkikai runs from a checkout of this repository.

Requirements:

- [git](https://git-scm.com/), [mise](https://mise.jdx.dev/) and [mpv](https://mpv.io/)
- optional:
  - `ffmpeg` for video thumbnails
  - `pactl` (PulseAudio or PipeWire) to choose the audio output
  - `curl` with SFTP support for SFTP downloads
  - `yt-dlp` to play links to video sites and show their titles and thumbnails

mise installs Python, Node and the dependencies:

```bash
git clone https://github.com/FichteFoll/konkikai.git
cd konkikai
mise trust          # allow the checkout's mise.toml, which defines the environment and tasks
mise install        # Python, uv and Node
mise run install    # backend and frontend dependencies
mise run serve      # build the web UI and start konkikai
```

Then open the address it logs, by default `http://127.0.0.1:5000`, in a browser,
or run `mise run serve --app` to open it in a window of its own.
Closing mpv stops konkikai.

To update, run `git pull`, `mise install` and `mise run serve`.

## Usage

1. **Set your name.**
   Import your Syncplay settings when konkikai offers it on the first start,
   or enter a "Username" in the settings under "Room".
2. **Join a room.**
   Enter `host[:port]/room`, for example `syncplay.pl/anime`, and press "Join".
3. **Add media.**
   Press "Add" in the playlist header
   to [add files, paths or URLs](docs/adding-media.md).
4. **Log in to AniList.**
   Open the [AniList](docs/anilist.md) menu in the header and log in.
5. **Use your phone as a remote.**
   Press "LAN off" to start the LAN listener,
   then open the address shown below the button on the phone
   and accept the certificate warning.

> [!WARNING]
> The LAN listener has no authentication:
> while it runs, anyone on your network can control playback and edit the playlist.
> Read [LAN clients](docs/lan-clients.md) before you start it.

## Documentation

- [All guides and reference pages](docs/README.md),
  including [the interface](docs/interface.md)
  and [playback and keyboard shortcuts](docs/playback.md)
- [Configuration](docs/configuration.md): `config.toml`, flags, environment variables and file locations
- [Changelog](CHANGELOG.md): the user-visible changes of each release
- [Contributing](CONTRIBUTING.md): development setup, checks and conventions

## License

konkikai is released under the [MIT License](LICENSE).

## The name

The name 今期会 (*konkikai*) joins 今期 (*konki*), this anime season,
with 会 (*kai*), a gathering,
as a pun on 同期会 (*dōkikai*), where 同期 means synchronization.
The logo's wheel holds the four seasons, one quarter per anime cour,
and the favicon highlights the current one.
