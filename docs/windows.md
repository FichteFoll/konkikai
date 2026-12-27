# Windows

konkikai runs on Windows from a portable package.
This page covers the package;
running from a checkout and building the package
are described in [Windows development and packaging](internals/windows.md).

## Install

Each GitHub Release carries a portable package, `konkikai-windows-<tag>.zip`.
Unpack it anywhere and run `konkikai.exe`.
There is no installer and no Start menu entry.

`konkikai.exe` opens the host UI in Microsoft Edge or Google Chrome in app mode,
a window without the browser's tabs and address bar,
with a browser profile of its own.
One of the two browsers must be installed.
Closing that window stops konkikai and mpv.

## mpv

> [!IMPORTANT]
> mpv is not bundled.
> Set its location under Settings, Playback, "mpv binary",
> or put `mpv.exe` next to `konkikai.exe` or on `PATH`.

"Import from Syncplay" also takes over the mpv path
that the official Syncplay client uses, see [Configuration](configuration.md#importing-from-syncplay).

When mpv is not found, the UI still opens,
so that you can set the path under Settings, Playback;
then restart konkikai.
See [Configuration](configuration.md#mpv) for the exact lookup order,
what happens when a set path is wrong,
mpv arguments and how they combine with your own `mpv.conf`.

## yt-dlp

Links to video sites such as YouTube need [yt-dlp](https://github.com/yt-dlp/yt-dlp),
which is not bundled either.
Put `yt-dlp.exe` next to `mpv.exe` or on `PATH`.
See [Configuration](configuration.md#mpv) for the other places where it is looked up.

## SFTP downloads

The package includes [curl](https://curl.se/windows/) for [downloads](downloads.md) over SFTP,
because the `curl.exe` that comes with Windows does not support SFTP.
To use another version, put its `curl.exe` next to `konkikai.exe`.
When running from a checkout, put it on `PATH`.

## Files

`config.toml` lives in `%APPDATA%\konkikai`,
everything else in `%LOCALAPPDATA%\konkikai`,
including the profile of the app-mode browser window.
konkikai writes its log to `konkikai.log` next to `konkikai.exe`,
replaced on every start.
See [Configuration](configuration.md#files) for the full list.

## Licenses

The `licenses` folder in the package has the licenses of konkikai
and of all software that comes with it.

The Python packages paramiko (LGPL 2.1) and aniparse (MPL 2.0) are unmodified.
They are included as source code, in `_internal\paramiko` and `_internal\aniparse`,
because their licenses require access to it.
The LGPL also lets you use konkikai with another version of paramiko:
replace the files in its folder and restart konkikai.

## Known gaps

- konkikai cannot list or switch audio devices on Windows,
  so the "Audio output" settings tab is hidden.
  Choose the device in mpv or in Windows instead.
- There is no installer, no Start menu entry and no bundled mpv or yt-dlp.

## Troubleshooting

- **The window stays black, or the browser console reports a module script MIME error.**
  The browser got no usable web UI.
  The package ships the web UI inside its folder,
  so unpack the whole zip again
  instead of copying `konkikai.exe` alone.
  konkikai itself serves JavaScript as `text/javascript`,
  because Windows often registers `.js` as `text/plain`,
  which the browser refuses for module scripts.
- **Nothing opens.**
  Look for "Edge/Chrome not found" in `konkikai.log`
  and install Edge or Chrome, or add it to `PATH`.
- **mpv does not start.**
  `konkikai.log` says why.
  Set the mpv binary under Settings, Playback, and restart konkikai.

## Search scripts on Windows

A search script is optional:
without one, konkikai uses its [built-in search](downloads.md#the-built-in-search).
The search script lists files on the SFTP server for the add sheet's search;
see [Downloads](downloads.md#the-search-script) for what it receives and must print.
On Windows:

- Where a relative name is looked up is described in the
  [search script contract](downloads.md#contract).
- A `.py` script needs Python on `PATH` (`python`, `python3` or `py`),
  since `konkikai.exe` is not a Python interpreter.
- A `.ps1` script runs with `powershell.exe -NoProfile -ExecutionPolicy Bypass -File`.
- `.bat` and `.cmd` scripts are refused,
  because characters in the search query could inject commands into `cmd.exe`.
  Use a `.py` or `.ps1` script instead.
- Any other file, such as an `.exe`, is run directly.
