import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Volume2 } from "lucide-react";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { isWakeLockSupported } from "@/lib/player/use-wake-lock";
import type { SkipSeconds, ThemePreference } from "@/lib/player/types";
import { cn } from "@/lib/utils";
import { AudioSettingsPanel } from "@/components/player/audio-settings";
import { playerctlApi, type AnilistNotice } from "@/lib/player/api";
import {
  disableNotifications,
  enableNotifications,
  notificationsEnabled,
  notificationsSupported,
} from "@/lib/player/system-notifications";
import { describeNoticeReason } from "@/lib/player/anilist-hold";
import { toast } from "sonner";

export function SettingsSheet({
  open,
  onOpenChange,
  theme,
  skipSeconds,
  keepAwake,
  mediaSessionEnabled,
  mediaSessionReady,
  autoplay,
  anilistUsername,
  anilistLoggedIn = false,
  anilistNotice = null,
  onTheme,
  onSkip,
  onKeepAwake,
  onMediaSessionEnabled,
  onAutoplay,
  onAnilistUsername,
  onAnilistAuthChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  theme: ThemePreference;
  skipSeconds: SkipSeconds;
  keepAwake: boolean;
  mediaSessionEnabled: boolean;
  mediaSessionReady: boolean;
  /** Shared server setting — Syncplay room autoplay. */
  autoplay: boolean;
  onTheme: (theme: ThemePreference) => void;
  onSkip: (value: SkipSeconds) => void;
  onKeepAwake: (value: boolean) => void;
  onMediaSessionEnabled: (value: boolean) => void;
  onAutoplay: (value: boolean) => void;
  anilistUsername: string;
  anilistLoggedIn?: boolean;
  /** Why this browser's AniList login was dropped by the server. */
  anilistNotice?: AnilistNotice | null;
  onAnilistUsername: (value: string) => void;
  /** Notify parent when this device's AniList session changes. */
  onAnilistAuthChange?: (state: { loggedIn: boolean; username?: string }) => void;
}) {
  const wakeOk = isWakeLockSupported();

  useEffect(() => {
    if (!open) return;
    void playerctlApi.syncplayRoom().then(
      (r) => {
        if (r?.ok) {
          setRoomDraft(r.room ?? "");
          setRoomConnected(Boolean(r.connected));
        }
      },
      () => {},
    );
    void playerctlApi.mediaDirectories().then(
      (r) => {
        if (r?.ok && Array.isArray(r.directories)) {
          setMediaDirs(r.directories);
          setMediaDirsDraft(r.directories.join("\n"));
        }
      },
      () => {},
    );
  }, [open]);

  const [anilistBusy, setAnilistBusy] = useState(false);
  const [anilistPinMode, setAnilistPinMode] = useState(false);
  const [anilistTokenPaste, setAnilistTokenPaste] = useState("");
  const [mediaDirs, setMediaDirs] = useState<string[]>([]);
  const [mediaDirsDraft, setMediaDirsDraft] = useState("");
  const [mediaDirsBusy, setMediaDirsBusy] = useState(false);
  const [roomsDraft, setRoomsDraft] = useState("");
  const [roomsBusy, setRoomsBusy] = useState(false);
  const [serversDraft, setServersDraft] = useState("");
  const [serversBusy, setServersBusy] = useState(false);
  const [ftpHost, setFtpHost] = useState("");
  const [ftpDownloadDir, setFtpDownloadDir] = useState("");
  const [rcloneRcAddr, setRcloneRcAddr] = useState("");
  const [searchScript, setSearchScript] = useState("");
  const [searchBusy, setSearchBusy] = useState(false);
  const [anilistSync, setAnilistSync] = useState(true);
  const [anilistPositionPercent, setAnilistPositionPercent] = useState("");
  const [anilistPlayedPercent, setAnilistPlayedPercent] = useState("");
  const [anilistSettingsBusy, setAnilistSettingsBusy] = useState(false);
  const [anilistNotify, setAnilistNotify] = useState(notificationsEnabled);
  useEffect(() => {
    void playerctlApi.syncplayRooms().then((r) => {
      if (Array.isArray(r?.rooms)) setRoomsDraft(r.rooms.join("\n"));
    });
    void playerctlApi.syncplayServers().then((r) => {
      if (Array.isArray(r?.servers)) setServersDraft(r.servers.join("\n"));
    });
    void playerctlApi.simulplaySettings().then((r) => {
      if (!r) return;
      if (typeof r.ftpHost === "string") setFtpHost(r.ftpHost);
      if (typeof r.ftpDownloadDir === "string") setFtpDownloadDir(r.ftpDownloadDir);
      if (typeof r.rcloneRcAddr === "string") setRcloneRcAddr(r.rcloneRcAddr);
      if (typeof r.searchScript === "string") setSearchScript(r.searchScript);
      if (typeof r.anilistSync === "string") {
        setAnilistSync(!["0", "false", "no", "off"].includes(r.anilistSync.trim().toLowerCase()));
      }
      if (typeof r.anilistPositionPercent === "string") setAnilistPositionPercent(r.anilistPositionPercent);
      if (typeof r.anilistPlayedPercent === "string") setAnilistPlayedPercent(r.anilistPlayedPercent);
    });
  }, []);
  const [roomDraft, setRoomDraft] = useState("");
  const [roomBusy, setRoomBusy] = useState(false);
  const [roomConnected, setRoomConnected] = useState(false);
  /**
   * Same public OAuth client Trackma uses. response_type=token → AniList pin page
   * with #access_token=… in the URL (no client secret, no per-user config).
   * https://github.com/z411/trackma/blob/master/trackma/utils.py
   */
  const ANILIST_AUTHORIZE_URL =
    "https://anilist.co/api/v2/oauth/authorize?client_id=537&response_type=token";

  /** Accept a bare JWT access token (AniList tokens start with eyJ). */
  const extractAccessToken = (raw: string): string | null => {
    const s = raw.trim();
    if (!s) return null;
    const token = (s.split(/[\s&]+/)[0] ?? s).trim();
    if (token.startsWith("eyJ") && token.length >= 20) return token;
    // Fallback: long opaque token without eyJ prefix
    if (/^[A-Za-z0-9._\-|]+$/.test(token) && token.length >= 40) return token;
    return null;
  };

  const tryClipboardToken = async () => {
    if (!navigator.clipboard?.readText) return;
    try {
      const text = (await navigator.clipboard.readText()).trim();
      // AniList access tokens are JWTs (header starts with eyJ). Ignore URLs / other junk.
      if (!text.startsWith("eyJ")) return;
      // Take the first whitespace-delimited token in case the user copied extra text
      const token = text.split(/[\s&]+/)[0] ?? text;
      if (token.length < 20) return;
      setAnilistTokenPaste(token);
    } catch {
      /* permission denied or insecure context — user can paste manually */
    }
  };

  const startAnilistLogin = () => {
    // Open immediately on the click gesture so mobile/desktop popup blockers allow it.
    const w = window.open(ANILIST_AUTHORIZE_URL, "_blank", "noopener,noreferrer");
    setAnilistPinMode(true);
    setAnilistTokenPaste("");
    if (!w) {
      toast.error("Pop-up blocked — allow pop-ups or open anilist.co/api/v2/oauth/authorize?client_id=537&response_type=token");
    } else {
      toast("Log in on AniList, copy the access token, then return here");
    }
  };

  const submitAnilistToken = async () => {
    const token = extractAccessToken(anilistTokenPaste);
    if (!token) {
      toast.error("Need an AniList access token (starts with eyJ)");
      return;
    }
    setAnilistBusy(true);
    try {
      const res = await playerctlApi.anilistLoginWithToken(token);
      if (!res.ok) {
        toast.error(res.error || "Login failed");
        return;
      }
      setAnilistPinMode(false);
      setAnilistTokenPaste("");
      if (res.username) onAnilistUsername(res.username);
      onAnilistAuthChange?.({ loggedIn: true, username: res.username });
      toast.success(res.username ? `AniList: logged in as ${res.username}` : "AniList: logged in");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Login failed");
    } finally {
      setAnilistBusy(false);
    }
  };

  /** Also clears a notice on the server, which is all a dismissal needs. */
  const logoutAnilist = async ({ quiet = false } = {}) => {
    setAnilistBusy(true);
    try {
      await playerctlApi.anilistLogout();
    } catch {
      /* ignore */
    } finally {
      setAnilistBusy(false);
      onAnilistAuthChange?.({ loggedIn: false });
      setAnilistPinMode(false);
      if (!quiet) toast("AniList: logged out");
    }
  };
  const secure =
    typeof window !== "undefined" ? window.isSecureContext : false;
  const [page, setPage] = useState<"main" | "audio">("main");

  useEffect(() => {
    if (!open) setPage("main");
  }, [open]);

  // When returning from the AniList tab, pull a JWT token from the clipboard into the field.
  useEffect(() => {
    if (!open || !anilistPinMode || anilistLoggedIn) return;
    const pull = () => {
      void tryClipboardToken();
    };
    const onVis = () => {
      if (document.visibilityState === "visible") pull();
    };
    window.addEventListener("focus", pull);
    document.addEventListener("visibilitychange", onVis);
    // Also try once when pin mode opens (user may already have a token)
    pull();
    return () => {
      window.removeEventListener("focus", pull);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [open, anilistPinMode, anilistLoggedIn]);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="bottom"
        className="mx-auto max-h-[85dvh] max-w-6xl overflow-y-auto pb-8 min-[72rem]:border-x"
      >
        {page === "audio" ? (
          <>
            <SheetHeader>
              <div className="flex items-center gap-1">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="size-8 shrink-0"
                  aria-label="Back to settings"
                  onClick={() => setPage("main")}
                >
                  <ChevronLeft className="size-5" />
                </Button>
                <div className="min-w-0">
                  <SheetTitle>Audio Settings</SheetTitle>
                </div>
              </div>
            </SheetHeader>
            <div className="mt-6">
              <AudioSettingsPanel active={open && page === "audio"} />
            </div>
          </>
        ) : (
          <>
            <SheetHeader>
              <SheetTitle>Settings</SheetTitle>
            </SheetHeader>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            Appearance
          </p>
          <div className="flex flex-wrap gap-2">
            {(["system", "light", "dark"] as ThemePreference[]).map((t) => (
              <Button
                key={t}
                type="button"
                size="sm"
                variant={theme === t ? "default" : "secondary"}
                onClick={() => onTheme(t)}
                className="capitalize"
              >
                {t}
              </Button>
            ))}
          </div>
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            Skip amount
          </p>
          <div className="flex flex-wrap gap-2">
            {([5, 10, 30] as SkipSeconds[]).map((s) => (
              <Button
                key={s}
                type="button"
                size="sm"
                variant={skipSeconds === s ? "default" : "secondary"}
                onClick={() => onSkip(s)}
              >
                {s}s
              </Button>
            ))}
          </div>
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            Syncplay
          </p>
          <div className="space-y-2 rounded-xl bg-secondary/60 px-3 py-3">
            <span className="block text-sm font-medium">Room</span>
            <span className="block text-xs text-muted-foreground">
              Empty = not connected. Changing room leaves the current one and joins the new name.
              {roomConnected ? " · Connected" : " · Offline"}
            </span>
            <div className="flex gap-2">
              <Input
                value={roomDraft}
                onChange={(e) => setRoomDraft(e.target.value)}
                placeholder="room name"
                className="font-mono text-sm"
                spellCheck={false}
              />
              <Button
                type="button"
                size="sm"
                variant="secondary"
                disabled={roomBusy}
                onClick={() => {
                  setRoomBusy(true);
                  void playerctlApi
                    .setSyncplayRoom(roomDraft.trim())
                    .then((r) => {
                      if (r?.ok) {
                        setRoomDraft(r.room ?? roomDraft.trim());
                        setRoomConnected(Boolean(r.connected));
                        toast.success(
                          r.connected
                            ? `Joined room ${r.room}`
                            : "Left room (offline)",
                        );
                      } else {
                        toast.error(r?.error || "Failed to change room");
                      }
                    })
                    .catch(() => toast.error("Failed to change room"))
                    .finally(() => setRoomBusy(false));
                }}
              >
                Apply
              </Button>
            </div>
          </div>
          <label className="flex cursor-pointer items-start justify-between gap-4 rounded-xl bg-secondary/60 px-3 py-3">
            <span className="min-w-0">
              <span className="block text-sm font-medium">Autoplay</span>
              <span className="mt-0.5 block text-xs text-muted-foreground">
                Shared server setting. When on, the room can start playback with a
                single real viewer (the server counts as a second ready client).
              </span>
            </span>
            <input
              type="checkbox"
              className="mt-1 size-4 accent-[var(--playing)]"
              checked={autoplay}
              onChange={(e) => onAutoplay(e.target.checked)}
            />
          </label>

          <div className="space-y-2 rounded-xl bg-secondary/60 px-3 py-3">
            <span className="block text-sm font-medium">Media directories</span>
            <span className="block text-xs text-muted-foreground">
              Paths written to syncplay.ini mediaSearchDirectories (one per line). File
              discovery uses basenames only.
            </span>
            <textarea
              className="mt-1 min-h-[5.5rem] w-full resize-y rounded-lg border border-border bg-background px-2.5 py-2 font-mono text-xs"
              value={mediaDirsDraft}
              onChange={(e) => setMediaDirsDraft(e.target.value)}
              spellCheck={false}
              placeholder="/path/to/videos"
            />
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={mediaDirsBusy}
              onClick={() => {
                const dirs = mediaDirsDraft
                  .split("\n")
                  .map((s) => s.trim())
                  .filter(Boolean);
                setMediaDirsBusy(true);
                void playerctlApi
                  .setMediaDirectories(dirs)
                  .then((r) => {
                    if (r?.ok && Array.isArray(r.directories)) {
                      setMediaDirs(r.directories);
                      setMediaDirsDraft(r.directories.join("\n"));
                      toast.success("Media directories saved");
                    } else {
                      toast.error(r?.error || "Failed to save");
                    }
                  })
                  .catch(() => toast.error("Failed to save"))
                  .finally(() => setMediaDirsBusy(false));
              }}
            >
              Save directories
            </Button>
          </div>

          <div className="space-y-2 rounded-xl bg-secondary/60 px-3 py-3">
            <span className="block text-sm font-medium">Rooms</span>
            <span className="block text-xs text-muted-foreground">
              Room names for the local dropdown (one per line). Stored as roomList in syncplay.ini.
            </span>
            <textarea
              className="mt-1 min-h-[4rem] w-full resize-y rounded-lg border border-border bg-background px-2.5 py-2 font-mono text-xs"
              value={roomsDraft}
              onChange={(e) => setRoomsDraft(e.target.value)}
              spellCheck={false}
            />
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={roomsBusy}
              onClick={() => {
                const rooms = roomsDraft.split("\n").map((s) => s.trim()).filter(Boolean);
                setRoomsBusy(true);
                void playerctlApi
                  .setSyncplayRooms(rooms)
                  .then((r) => {
                    if (r?.ok && Array.isArray(r.rooms)) {
                      setRoomsDraft(r.rooms.join("\n"));
                      toast.success("Rooms saved");
                    } else toast.error("Failed to save rooms");
                  })
                  .catch(() => toast.error("Failed to save rooms"))
                  .finally(() => setRoomsBusy(false));
              }}
            >
              Save rooms
            </Button>
          </div>

          <div className="space-y-2 rounded-xl bg-secondary/60 px-3 py-3">
            <span className="block text-sm font-medium">Servers</span>
            <span className="block text-xs text-muted-foreground">
              host:port list (one per line). Uses publicServers in syncplay.ini. Active server is still server_data host/port.
            </span>
            <textarea
              className="mt-1 min-h-[4rem] w-full resize-y rounded-lg border border-border bg-background px-2.5 py-2 font-mono text-xs"
              value={serversDraft}
              onChange={(e) => setServersDraft(e.target.value)}
              spellCheck={false}
              placeholder="syncplay.pl:8999"
            />
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={serversBusy}
              onClick={() => {
                const servers = serversDraft.split("\n").map((s) => s.trim()).filter(Boolean);
                setServersBusy(true);
                void playerctlApi
                  .setSyncplayServers(servers)
                  .then((r) => {
                    if (r?.ok && Array.isArray(r.servers)) {
                      setServersDraft(r.servers.join("\n"));
                      toast.success("Servers saved");
                    } else toast.error("Failed to save servers");
                  })
                  .catch(() => toast.error("Failed to save servers"))
                  .finally(() => setServersBusy(false));
              }}
            >
              Save servers
            </Button>
          </div>

          <div className="space-y-2 rounded-xl bg-secondary/60 px-3 py-3">
            <span className="block text-sm font-medium">Search / download</span>
            <span className="block text-xs text-muted-foreground">
              Stored in [simulplay] of syncplay.ini. External searchScript only (prints one path per line). No built-in FTP catalog.
            </span>
            <label className="block text-xs text-muted-foreground">FTP host</label>
            <Input value={ftpHost} onChange={(e) => setFtpHost(e.target.value)} className="font-mono text-xs" />
            <label className="block text-xs text-muted-foreground">Download directory</label>
            <Input value={ftpDownloadDir} onChange={(e) => setFtpDownloadDir(e.target.value)} className="font-mono text-xs" />
            <label className="block text-xs text-muted-foreground">rclone RC address</label>
            <Input value={rcloneRcAddr} onChange={(e) => setRcloneRcAddr(e.target.value)} className="font-mono text-xs" placeholder="127.0.0.1:5572" />
            <label className="block text-xs text-muted-foreground">Search script (name or path)</label>
            <Input value={searchScript} onChange={(e) => setSearchScript(e.target.value)} className="font-mono text-xs" placeholder="/path/to/search-script" />
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={searchBusy}
              onClick={() => {
                setSearchBusy(true);
                void playerctlApi
                  .setSimulplaySettings({
                    ftpHost,
                    ftpDownloadDir,
                    rcloneRcAddr,
                    searchScript,
                  })
                  .then(() => toast.success("Search settings saved"))
                  .catch(() => toast.error("Failed to save"))
                  .finally(() => setSearchBusy(false));
              }}
            >
              Save search settings
            </Button>
          </div>

        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            System
          </p>
          <button
            type="button"
            onClick={() => setPage("audio")}
            className="flex w-full items-center gap-3 rounded-xl bg-secondary/60 px-3 py-3 text-left hover:bg-secondary"
          >
            <Volume2 className="size-5 shrink-0 text-muted-foreground" />
            <span className="min-w-0 flex-1 text-sm font-medium">Audio Settings</span>
            <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
          </button>
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            Power
          </p>

          <label className="flex cursor-pointer items-start justify-between gap-4 rounded-xl bg-secondary/60 px-3 py-3">
            <span className="min-w-0">
              <span className="block text-sm font-medium">Lock-screen media controls</span>
              <span className="mt-0.5 block text-xs text-muted-foreground">
                Plays a near-silent audio loop so the OS shows media keys. Uses a little extra
                battery — turn off when you do not need them.
                {mediaSessionEnabled && mediaSessionReady
                  ? " · Active"
                  : mediaSessionEnabled
                    ? " · Waiting for a tap to start"
                    : ""}
              </span>
            </span>
            <input
              type="checkbox"
              className="mt-1 size-4 accent-[var(--playing)]"
              checked={mediaSessionEnabled}
              onChange={(e) => onMediaSessionEnabled(e.target.checked)}
            />
          </label>

          <label
            className={cn(
              "flex items-start justify-between gap-4 rounded-xl bg-secondary/60 px-3 py-3",
              wakeOk ? "cursor-pointer" : "opacity-70",
            )}
          >
            <span className="min-w-0">
              <span className="block text-sm font-medium">Keep screen awake</span>
              <span className="mt-0.5 block text-xs text-muted-foreground">
                {wakeOk
                  ? "Uses the Screen Wake Lock API while this page is visible."
                  : secure
                    ? "Wake Lock is not available in this browser."
                    : "Requires HTTPS (or localhost). Plain http://LAN-IP is not a secure context — use a cert or open via localhost."}
              </span>
            </span>
            <input
              type="checkbox"
              className="mt-1 size-4 accent-[var(--playing)]"
              checked={keepAwake}
              disabled={!wakeOk}
              onChange={(e) => onKeepAwake(e.target.checked)}
            />
          </label>
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            How to use
          </p>
          <ul className="space-y-2 rounded-xl bg-secondary/60 px-3 py-3 text-sm text-muted-foreground">
            <li>
              <span className="font-medium text-foreground">Drag</span> — hold the grip on the
              left of a row, then move to reorder.
            </li>
            <li>
              <span className="font-medium text-foreground">Long-press the grip</span> — multi-select;
              tap rows to toggle, drag a selected grip to move the block. Header actions become
              Queue/Next, Delete, and Clear (sticky while you scroll).
            </li>
            <li>
              <span className="font-medium text-foreground">Swipe left</span> on a row — play next
              if it is already above a separator line; otherwise queue it just above the separator.
            </li>
            <li>
              <span className="font-medium text-foreground">Swipe right</span> — select or deselect
              that row.
            </li>
            <li>
              <span className="font-medium text-foreground">Double-tap a title</span> — play that
              item now.
            </li>
            <li>
              <span className="font-medium text-foreground">Long-press a title</span> — copy the
              parsed name; in multi-select, selects the range from the last selected row through
              this one (inclusive).
            </li>
            <li>
              <span className="font-medium text-foreground">⋯ menu</span> — edit the original
              Syncplay line or remove the row.
            </li>
            <li>
              <span className="font-medium text-foreground">Transport</span> — next/prev skip
              chapters when present; long-press next/prev jumps to the next/previous playlist
              item. Skip buttons use your skip amount.
            </li>
          </ul>
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            AniList
          </p>
          {anilistNotice && !anilistLoggedIn ? (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/60 bg-destructive/10 px-3 py-2 text-xs text-destructive">
              <p className="min-w-0 flex-1">
                Your AniList login {describeNoticeReason(anilistNotice.reason)}. Log in again.
              </p>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="shrink-0"
                disabled={anilistBusy}
                onClick={() => void logoutAnilist({ quiet: true })}
              >
                Dismiss
              </Button>
            </div>
          ) : null}
          <div className="flex gap-2">
            <Input
              value={anilistUsername}
              onChange={(e) => onAnilistUsername(e.target.value.trimStart())}
              onBlur={(e) => onAnilistUsername(e.target.value.trim())}
              placeholder="AniList username"
              autoComplete="username"
              autoCapitalize="off"
              spellCheck={false}
              className="min-w-0 flex-1 font-mono text-sm"
            />
            {anilistLoggedIn ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                className="shrink-0"
                disabled={anilistBusy}
                onClick={() => void logoutAnilist()}
              >
                Log out
              </Button>
            ) : (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                className="shrink-0"
                disabled={anilistBusy}
                onClick={() => startAnilistLogin()}
              >
                Log in
              </Button>
            )}
          </div>
          {anilistPinMode && !anilistLoggedIn ? (
            <div className="flex gap-2">
              <Input
                value={anilistTokenPaste}
                onChange={(e) => setAnilistTokenPaste(e.target.value)}
                placeholder="Access token (eyJ…)"
                autoComplete="off"
                className="min-w-0 flex-1 font-mono text-sm"
                onKeyDown={(e) => {
                  if (e.key === "Enter") void submitAnilistToken();
                }}
              />
              <Button
                type="button"
                size="sm"
                className="shrink-0"
                disabled={anilistBusy || !anilistTokenPaste.trim()}
                onClick={() => void submitAnilistToken()}
              >
                Confirm
              </Button>
            </div>
          ) : null}

          {anilistLoggedIn ? (
            <label
              className={cn(
                "flex items-start justify-between gap-4 rounded-xl bg-secondary/60 px-3 py-3",
                notificationsSupported() ? "cursor-pointer" : "opacity-70",
              )}
            >
              <span className="min-w-0">
                <span className="block text-sm font-medium">Notify about updates</span>
                <span className="mt-0.5 block text-xs text-muted-foreground">
                  {notificationsSupported()
                    ? "Shows a system notification when a show's progress is updated while this page is in the background."
                    : "Requires HTTPS (or localhost) and a browser with notifications."}
                </span>
              </span>
              <input
                type="checkbox"
                className="mt-1 size-4 accent-[var(--playing)]"
                disabled={!notificationsSupported()}
                checked={anilistNotify}
                onChange={(e) => {
                  if (!e.target.checked) {
                    disableNotifications();
                    setAnilistNotify(false);
                    return;
                  }
                  void enableNotifications().then((ok) => {
                    setAnilistNotify(ok);
                    if (!ok) toast.error("Notifications are blocked for this site");
                  });
                }}
              />
            </label>
          ) : null}

          {anilistLoggedIn ? (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              className="w-full"
              disabled={anilistBusy}
              onClick={() => {
                void (async () => {
                  setAnilistBusy(true);
                  try {
                    const res = await playerctlApi.anilistCacheFlush();
                    if (!res.ok) {
                      toast.error(res.error || "Could not flush cache");
                      return;
                    }
                    window.dispatchEvent(new Event("pctl-anilist-cache-flushed"));
                    toast.success(
                      `AniList lists reloaded` +
                        (typeof res.ingestedEntries === "number"
                          ? ` (${res.ingestedEntries} entries)`
                          : "") +
                        " — refreshing colors",
                    );
                  } catch (e) {
                    toast.error(e instanceof Error ? e.message : "Could not flush cache");
                  } finally {
                    setAnilistBusy(false);
                  }
                })();
              }}
            >
              Flush list cache
            </Button>
          ) : null}
          <div className="space-y-2 rounded-xl bg-secondary/60 px-3 py-3">
            <span className="block text-sm font-medium">Watching progress</span>
            <span className="block text-xs text-muted-foreground">
              Stored in [simulplay] of syncplay.ini and applies to every device.
            </span>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={anilistSync}
                onChange={(e) => setAnilistSync(e.target.checked)}
              />
              Update watching progress
            </label>
            <label className="block text-xs text-muted-foreground">
              Update once position reaches (% of length)
            </label>
            <Input
              type="number"
              min={1}
              max={100}
              value={anilistPositionPercent}
              onChange={(e) => setAnilistPositionPercent(e.target.value)}
              className="font-mono text-xs"
              placeholder="50"
            />
            <label className="block text-xs text-muted-foreground">
              Update after playing at least (% of length)
            </label>
            <Input
              type="number"
              min={1}
              max={100}
              value={anilistPlayedPercent}
              onChange={(e) => setAnilistPlayedPercent(e.target.value)}
              className="font-mono text-xs"
              placeholder="25"
            />
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={anilistSettingsBusy}
              onClick={() => {
                setAnilistSettingsBusy(true);
                void playerctlApi
                  .setSimulplaySettings({
                    anilistSync: anilistSync ? "1" : "0",
                    anilistPositionPercent,
                    anilistPlayedPercent,
                  })
                  .then(() => toast.success("AniList settings saved"))
                  .catch(() => toast.error("Failed to save"))
                  .finally(() => setAnilistSettingsBusy(false));
              }}
            >
              Save AniList settings
            </Button>
          </div>
          {anilistLoggedIn ? (
            <div className="space-y-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
              <p className="font-medium text-foreground">Playlist color hints</p>
              <p>
                <span className="font-medium text-foreground">Episode numbers</span>
              </p>
              <ul className="list-inside list-disc space-y-0.5">
                <li>
                  <span className="font-semibold text-red-600 dark:text-red-400">Red</span> — above
                  the current item, with a real skip/order problem: some episode between your
                  AniList progress and this number is not sitting between the current row and
                  this one.
                </li>
                <li>
                  <span className="font-semibold text-yellow-500 dark:text-yellow-300">Yellow</span>{" "}
                  — at/below current, more than one ahead of your list, and intermediate
                  episodes are not between the current row and this one (playing it would not
                  advance AniList, or order is wrong).
                </li>
                <li>
                  <span className="font-semibold text-emerald-600 dark:text-emerald-400">Green</span>{" "}
                  — next episode for AniList (progress is one below), or the current row when
                  progress is already at/above this episode.
                </li>
                <li>
                  <span className="font-semibold text-blue-600 dark:text-blue-400">Blue</span> — not
                  the current row, and your list progress is already at/above this episode.
                </li>
              </ul>
              <p className="pt-1">
                <span className="font-medium text-foreground">Show titles</span>
              </p>
              <ul className="list-inside list-disc space-y-0.5">
                <li>
                  <span className="font-semibold text-red-600 dark:text-red-400">Red</span> — matched
                  on AniList but not on your list.
                </li>
                <li>
                  <span className="font-semibold text-yellow-500 dark:text-yellow-300">Yellow</span> —{" "}
                  dropped.
                </li>
                <li>
                  <span className="font-semibold text-emerald-600 dark:text-emerald-400">Green</span>{" "}
                  — completed.
                </li>
                <li>
                  <span className="font-semibold text-blue-600 dark:text-blue-400">Blue</span> — paused
                  or planning.
                </li>
                <li>Watching / repeating — normal text.</li>
              </ul>
            </div>
          ) : null}
        </section>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
