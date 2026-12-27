# LAN clients

Phones, tablets and laptops on the same network as the host
can control konkikai through the remote UI.
They reach it through the LAN listener,
an HTTPS server on port 8080 that is off until you start it.
The host UI itself is only reachable from the host,
on the loopback address `127.0.0.1`.

> [!WARNING]
> The LAN listener has no authentication.
> While it runs, anyone who can reach port 8080 on the host
> can control playback, edit the room's playlist,
> queue downloads and browse the media directories.
> Start it only on networks you trust,
> and turn it off when nobody needs it.

## Starting the listener

The host UI has a "LAN off" button next to the join control.
Pressing it starts the listener and turns the button into "LAN on";
pressing it again stops the listener
and disconnects every open remote UI at once.

The listener does not stay on across restarts.
To start it with konkikai,
pass `--lan` or set `KONKIKAI_LAN`,
see [Configuration](configuration.md).

The port is always 8080.
If another program uses it, the listener does not start
and the button stays off;
with `--lan` or `KONKIKAI_LAN`, konkikai then does not start at all.

## Opening the remote UI

While the listener runs,
the host UI shows the address of the remote UI below the "LAN on" button,
for example `https://192.168.1.20:8080/`.
Open it in the browser of the other device.
If the host has several addresses, for example because of a VPN or containers,
the host UI shows the one it uses for outgoing connections
and lists the others in the tooltip.
Try those if the first one does not work.
The host's name works too where the network resolves it.

The listener uses a self-signed certificate,
so the browser warns about it on the first visit.
Accept the warning to continue.

konkikai generates the certificate when the listener starts for the first time,
valid for ten years,
and stores it in the `certs` folder of konkikai's data directory
(see [Configuration](configuration.md#files) for where that is).
The certificate covers the host's name and the addresses it had at that time.
When the host's address changes, delete the `certs` folder
and start the listener again to generate a new certificate,
then accept the new one on each device.

## Installing the remote UI as an app

The remote UI can be installed as an app on phones and tablets,
which puts an icon on the home screen
and opens the remote UI in its own window
without the browser's address bar, tabs and toolbars.

- In Chrome, open the menu and choose "Add to home screen", then "Install".
- In Firefox, open the menu and choose "Add app to Home screen".

If the browser only offers a plain shortcut
that opens the remote UI in a normal tab,
it does not trust the self-signed certificate enough to install the app.

## Firewall

Allow inbound TCP connections to port 8080 on the host,
for example with `sudo ufw allow 8080/tcp` on Linux with ufw.
The listener accepts connections on every network interface of the host.

## Why HTTPS

Browsers treat plain `http://` pages on a LAN address as insecure
and disable features the remote UI uses there:
keeping the screen on,
reading the clipboard,
lock-screen media controls
and system notifications.
The host UI does not need HTTPS for them,
since browsers treat the loopback address as secure.

## What LAN clients can do

The remote UI on a LAN client can:

- control playback: play and pause, seek, volume and mute,
  chapters, qualities, video, audio and subtitle tracks (see [Playback](playback.md)),
- edit the playlist and pick the current item (see [Playlist](playlist.md)),
- browse and search the media directories and SFTP,
  add media and queue and manage downloads
  (see [Adding media](adding-media.md) and [Downloads](downloads.md)),
- log in to AniList with its own account,
  fix AniList matches, correct series titles
  and change the progress rule, which applies to everyone
  (see [AniList](anilist.md)),
- change the host's audio output under Settings, "Audio output"
  (not on a Windows host),
- change its own settings under Settings, "This device".

## What LAN clients cannot do

The backend refuses these to LAN clients:

- start or stop the LAN listener,
- join or leave a room or switch the server,
- change anything under Settings, "Room",
  which the remote UI does not show:
  the Syncplay name, the recent rooms, the trusted domains
  and the import from Syncplay,
- change anything under Settings, "Library",
  which the remote UI does not show either:
  media directories, series titles, file name rules, link titles, the search script,
  SFTP and download settings, and mpv,
- switch "Update AniList from playback", which applies to every account,
- list or remove the AniList accounts of other browsers
  or switch their progress updates,
- open links in the host's browser,
- trust a domain from the playlist row menu.

The remote UI also does not show the room log and the server's message of the day;
see [Rooms](rooms.md) for what it shows instead.
How the remote UI differs from the host UI in layout
is described in [Interface](interface.md).
