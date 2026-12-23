<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="media/konkikai-logo-dark.svg">
    <img alt="konkikai" src="media/konkikai-logo-light.svg" width="345">
  </picture>
</h1>

konkikai is a [Syncplay](https://syncplay.pl) client for watching anime together.
It joins a Syncplay room, plays the room's videos in mpv,
and lets you run everything from a browser:
the room, the shared playlist, your AniList list and downloads,
on the computer that plays the video
and from phones and laptops on the same network.
It runs on Linux and Windows.

<table>
  <tr>
    <td><img src="docs/images/host.png" alt="The host UI with the room, its log and the shared playlist" width="600"></td>
    <td><img src="docs/images/remote-phone.png" alt="The remote UI on a phone, with the current episode and the playback controls" width="220"></td>
  </tr>
  <tr>
    <td>The host UI, in the browser on the computer that runs konkikai</td>
    <td>The remote UI on a phone</td>
  </tr>
</table>

See [The interface](docs/interface.md) for all views.

## Features

- **A Syncplay client that owns mpv.**
  konkikai starts mpv, joins a room like the official Syncplay client,
  and keeps mpv in sync with everyone else in it,
  whether they use Syncplay or konkikai.
  See [Rooms and sync](docs/rooms.md) and [Playback](docs/playback.md).
- **A shared playlist with sections.**
  Add, reorder, queue and group the room's videos,
  with markers that split the playlist into named sections.
  See [The playlist](docs/playlist.md) and [Adding media](docs/adding-media.md).
- **Phones and laptops as remotes.**
  Start the LAN listener,
  and every device on the network can control playback,
  including from the lock screen.
  See [LAN clients](docs/lan-clients.md).
- **AniList progress and matching.**
  Everyone logged in gets their AniList progress updated while watching,
  and the playlist shows which episode comes next on your list.
  See [AniList](docs/anilist.md).
- **Your library and SFTP downloads.**
  Browse local media directories and an SFTP server,
  find episodes with the built-in search,
  or with a search script of your own for large servers,
  and download them in a queue that can be paused and resumed.
  See [Downloads](docs/downloads.md).
- **Syncplay settings import.**
  On the first start, konkikai offers to take over
  the server, room, name and other settings of an installed Syncplay client.
  See [Rooms and sync](docs/rooms.md#importing-from-syncplay).
- **Linux and Windows.**
  Run it from a checkout on Linux,
  or from the portable package on Windows.

## Installation

### Windows

Each [GitHub Release](https://github.com/FichteFoll/konkikai/releases)
carries a portable package, `konkikai-windows-<tag>.zip`.
Unpack it and run `konkikai.exe`,
which opens konkikai in Edge or Chrome.
See [Windows](docs/windows.md) for the details and known gaps.

> [!IMPORTANT]
> mpv is not included:
> put `mpv.exe` next to `konkikai.exe` or on `PATH`.

### Linux

There is no package yet;
konkikai runs from a checkout of this repository.

Requirements:

- [git](https://git-scm.com/), [mise](https://mise.jdx.dev/) and [mpv](https://mpv.io/)
- optional: `ffmpeg` for video thumbnails,
  `pactl` (PulseAudio or PipeWire) to choose the audio output,
  `curl` and credentials in `~/.netrc` for SFTP downloads,
  and `yt-dlp` for the titles of video URLs

mise installs Python, Node and the dependencies:

```bash
git clone https://github.com/FichteFoll/konkikai.git
cd konkikai
mise trust          # allow the checkout's mise.toml, which defines the environment and tasks
mise install        # Python, uv and Node
mise run install    # backend and frontend dependencies
mise run serve      # build the web UI and start konkikai
```

Then open `http://127.0.0.1:5000` in a browser.
If port 5000 is taken, konkikai picks another one
and logs the address it is using ("Loopback ready at ...").
konkikai does not open a browser by itself on Linux.
Closing mpv stops konkikai.

To update, run `git pull` and then `mise run serve`,
which installs changed dependencies and rebuilds the web UI.
Run `mise install` first when the Python or Node version in `mise.toml` changed.

## Usage

1. **Set your name.**
   On the first start, accept the offer to import your Syncplay settings,
   or open the settings, "Room",
   and enter your "Username".
   See [Rooms and sync](docs/rooms.md).
2. **Join a room.**
   Type the address as `host[:port]/room`, for example `syncplay.pl/anime`,
   and press "Join",
   or pick a recent room from the dropdown, which joins it at once.
   konkikai opens the room's current video in mpv,
   paused at the room's position, and plays along with the room.
3. **Add media.**
   Press "Add" in the playlist header
   to add files from your media directories, a path or a URL.
   See [Adding media](docs/adding-media.md).
4. **Use your phone as a remote.**
   Press "LAN :8080 off" to start the LAN listener,
   then open `https://<your-computer's-address>:8080/` on the phone
   and accept the certificate warning.
   See [LAN clients](docs/lan-clients.md).
5. **Log in to AniList.**
   Open the AniList menu in the header and log in,
   so that your progress is updated while you watch.
   See [AniList](docs/anilist.md).

> [!WARNING]
> The LAN listener has no authentication:
> while it runs, anyone on your network can control playback and edit the playlist.
> See [LAN clients](docs/lan-clients.md) before you start it.

[The interface](docs/interface.md) explains the views and the settings,
[Playback](docs/playback.md) the controls and keyboard shortcuts.

## Configuration

Every setting can be changed in the app's settings.
konkikai stores them in `config.toml`;
the [configuration reference](docs/configuration.md) describes the file,
command-line flags, environment variables and where konkikai keeps its files.

## More

- [Documentation](docs/README.md): all guides and reference pages
- [Contributing](CONTRIBUTING.md): development setup, checks and conventions

## License

konkikai is released under the [MIT License](LICENSE).

## The name

The name 今期会 (*konkikai*) joins 今期 (*konki*), this anime season,
with 会 (*kai*), a gathering,
as a pun on 同期会 (*dōkikai*), where 同期 means synchronization.
The logo's wheel holds the four seasons, one quarter per anime cour,
and the favicon highlights the current one.
