# konkikai documentation

The [README](../README.md) covers what konkikai is, how to install it and the first steps.
The pages below go into the details.

## Using konkikai

- [The interface](interface.md): the host UI and the remote UI, their layouts, the header and the settings
- [Playback](playback.md): now playing, the transport and seek bar, the info panel, media controls and keyboard shortcuts
- [The playlist](playlist.md): rows, badges and AniList colours, sections, sub-playlists, Next and Queue, selection, drag and drop, swipes and the row menu
- [Adding media](adding-media.md): the add sheet's tabs, paths and URLs, and dropping files
- [Rooms and sync](rooms.md): servers and rooms, readiness, how sync behaves, sub-playlists and hidden rooms, missing files and trusted domains
- [LAN clients](lan-clients.md): the LAN listener, its certificate and firewall, and what LAN clients may do
- [AniList](anilist.md): logging in, which accounts get updates, when progress is written, matching, scores and notifications
- [Downloads](downloads.md): SFTP setup, searching the server, the download queue and partial files

## Reference

- [Configuration](configuration.md): `config.toml`, command-line flags, environment variables, file locations and the Syncplay import
- [File names](file-names.md): how file names are read, series titles and file name rules
- [Windows](windows.md): the portable package, mpv, yt-dlp, known gaps and troubleshooting

## Internals

For contributors; see also [CONTRIBUTING.md](../CONTRIBUTING.md).

- [Architecture](internals/architecture.md): the process, mpv, the two listeners, `/api/capabilities`, the event stream and the frontend state
- [Syncplay internals](internals/syncplay.md): Hello and features, reconnects, joining, drift correction, leases, playlist operations, file matching and end of file
- [AniList internals](internals/anilist.md): sessions and holds, the watch tracker, write rules, title resolution, caches and scores
- [Media internals](internals/media.md): the media index, the parse pipeline, download candidates, download internals, thumbnails, IMDb and URL titles
- [Windows development and packaging](internals/windows.md): running from a checkout on Windows, building the portable package and releasing it
