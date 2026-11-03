import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Group, ListPlus, Plus, Settings, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import {
  ANILIST_USER_KEY,
  useAnilistSync,
  readAnilistLoggedIn,
  writeAnilistLoggedIn,
} from "@/lib/player/use-anilist-sync";
import {
  describeNoticeReason,
  readHoldMemory,
  shouldAddHold,
  writeHoldMemory,
} from "@/lib/player/anilist-hold";
import { AnilistAccounts } from "@/components/player/anilist-accounts";
import { AnilistPill } from "@/components/player/anilist-pill";
import { NowPlaying } from "@/components/player/now-playing";
import { Transport } from "@/components/player/transport";
import { PlayerSwitcher } from "@/components/player/player-switcher";
import { Playlist } from "@/components/player/playlist";
import { MarkerDialog } from "@/components/player/marker-dialog";
import { ConfirmDialog } from "@/components/player/confirm-dialog";
import { ConnectionOverlay } from "@/components/player/connection-overlay";
import { AddSheet } from "@/components/player/add-sheet";
import { SettingsSheet } from "@/components/player/settings-sheet";
import { Button } from "@/components/ui/button";
import {
  getActiveTrack,
  startPlayerBackendSync,
  usePlayerStore,
  isQueueAboveSeparatorAction,
  isQueueAboveSeparatorActionMany,
} from "@/lib/player/store";
import { useMediaSession } from "@/lib/player/use-media-session";
import { useStickToBottom } from "@/lib/player/use-stick-to-bottom";
import { readStoredTheme, useThemeEffect } from "@/lib/player/use-theme";
import { formatFileSize } from "@/lib/player/format";
import { cn } from "@/lib/utils";
import { useWakeLock } from "@/lib/player/use-wake-lock";
import type { PlayerId } from "@/lib/player/types";
import {
  anilistReleaseUrl,
  playerctlApi,
  type AnilistNotice,
  type AnilistSyncState,
} from "@/lib/player/api";
import {
  isStreamOpen,
  streamHasTopic,
  subscribeOpen,
  subscribeTopic,
} from "@/lib/player/event-stream";

type RoomPayload = Awaited<ReturnType<typeof playerctlApi.room>>;

function isTextEntry(target: HTMLElement | null): boolean {
  if (!target) return false;
  return target.isContentEditable || !!target.closest("input, textarea, select");
}

export function AppShell() {
  const [mounted, setMounted] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [groupOpen, setGroupOpen] = useState(false);
  /** Selection awaiting confirmation of its removal. */
  const [pendingDeleteIds, setPendingDeleteIds] = useState<string[] | null>(null);
  const [roomUsers, setRoomUsers] = useState<RoomPayload["users"]>([]);
  const [roomLog, setRoomLog] = useState<string[]>([]);
  const roomLogRef = useStickToBottom<HTMLPreElement>(roomLog);
  const [roomName, setRoomName] = useState<string>("");
  const [lanRunning, setLanRunning] = useState(false);
  const [roomList, setRoomList] = useState<string[]>([]);
  const [roomEditing, setRoomEditing] = useState(false);

  const [anilistUsername, setAnilistUsername] = useState(() => {
    try {
      return localStorage.getItem(ANILIST_USER_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const [anilistLoggedIn, setAnilistLoggedIn] = useState(() => readAnilistLoggedIn());
  /** The logged-in account; `anilistUsername` is also an editable lookup name. */
  const [anilistAccountName, setAnilistAccountName] = useState("");
  const [anilistSyncState, setAnilistSyncState] = useState<AnilistSyncState | null>(null);
  const [anilistNotice, setAnilistNotice] = useState<AnilistNotice | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  // Read by the `pagehide` handler, which would otherwise see a stale closure.
  const anilistSyncRef = useRef<AnilistSyncState | null>(null);
  /** From `/api/capabilities`; `null` until known, since a host tab must never add holds. */
  const anilistLocalRef = useRef<boolean | null>(null);
  /** Set from a hold request until the status load that follows it has finished. */
  const holdPendingRef = useRef(false);
  /** A refresh during a pending hold skipped its decision and has to be repeated. */
  const refreshSkippedRef = useRef(false);
  /** Concurrent refreshes may answer out of order; only the latest request applies. */
  const statusRequestRef = useRef(0);
  const shownNoticeRef = useRef<string | null>(null);

  useAnilistSync(anilistLoggedIn);

  const rememberAnilistUsername = useCallback((username: string) => {
    setAnilistUsername(username);
    try {
      localStorage.setItem(ANILIST_USER_KEY, username);
    } catch {
      /* ignore */
    }
  }, []);

  /**
   * Fetch and apply this browser's AniList status;
   * `undefined` when the request failed or a later one was started meanwhile.
   */
  const loadAnilistStatus = useCallback(async () => {
    const request = ++statusRequestRef.current;
    let res: Awaited<ReturnType<typeof playerctlApi.anilistAuthStatus>>;
    try {
      res = await playerctlApi.anilistAuthStatus();
    } catch {
      return undefined;
    }
    if (request !== statusRequestRef.current) return undefined;
    const sync = res.loggedIn ? (res.sync ?? null) : null;
    setAnilistLoggedIn(res.loggedIn);
    writeAnilistLoggedIn(res.loggedIn);
    setAnilistAccountName(res.loggedIn ? (res.username ?? "") : "");
    if (res.loggedIn && res.username) rememberAnilistUsername(res.username);
    setAnilistSyncState(sync);
    anilistSyncRef.current = sync;

    const notice = res.notice ?? null;
    setAnilistNotice(notice);
    const noticeKey = notice ? `${notice.reason}:${notice.username}` : null;
    if (noticeKey !== shownNoticeRef.current) {
      shownNoticeRef.current = noticeKey;
      if (notice) {
        toast.error(
          `AniList login for ${notice.username} ${describeNoticeReason(notice.reason)} - log in again`,
          {
            duration: 30_000,
            action: { label: "Log in", onClick: () => setSettingsOpen(true) },
          },
        );
      }
    }
    return { loggedIn: res.loggedIn, sync };
  }, [rememberAnilistUsername]);

  const resolveAnilistLocal = useCallback(async () => {
    if (anilistLocalRef.current === null) {
      try {
        const caps = await playerctlApi.capabilities();
        if (typeof caps?.local === "boolean") anilistLocalRef.current = caps.local;
      } catch {
        /* retried on the next refresh */
      }
    }
    return anilistLocalRef.current;
  }, []);

  /**
   * Refresh the AniList status and, in a remote tab, follow the account state
   * by adding this tab's hold (see `shouldAddHold`).
   */
  const refreshAnilist = useCallback(async (): Promise<void> => {
    const memory = readHoldMemory();
    const [status, local] = await Promise.all([loadAnilistStatus(), resolveAnilistLocal()]);
    if (holdPendingRef.current) {
      refreshSkippedRef.current = true;
      return;
    }
    if (!status) return;
    const { loggedIn, sync } = status;
    // While the locality is unknown, a tab that would hold as a remote tab
    // defers both the hold and the memory write: writing `held: false` now
    // would forget a hold that a reload has to re-add.
    const addHold = shouldAddHold({ local: local ?? false, loggedIn, sync, memory });
    if (!addHold) {
      writeHoldMemory({ held: sync?.heldHere ?? false, offEpoch: sync?.offEpoch ?? 0 });
      return;
    }
    if (local === null) return;
    holdPendingRef.current = true;
    try {
      const res = await playerctlApi.anilistSetSync(true);
      if (res.sync) {
        writeHoldMemory({ held: res.sync.heldHere, offEpoch: res.sync.offEpoch });
      }
      await loadAnilistStatus();
    } catch {
      /* the server state is unchanged, so no event retriggers this */
    } finally {
      holdPendingRef.current = false;
    }
    if (refreshSkippedRef.current) {
      refreshSkippedRef.current = false;
      await refreshAnilist();
    }
  }, [loadAnilistStatus, resolveAnilistLocal]);

  useEffect(() => {
    void refreshAnilist();
    const refresh = () => void refreshAnilist();
    const onVisibility = () => {
      if (document.visibilityState === "visible") refresh();
    };
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) refresh();
    };
    let wasOpen = isStreamOpen();
    const unsubscribeOpen = subscribeOpen((open) => {
      if (open && !wasOpen) refresh();
      wasOpen = open;
    });
    const unsubscribeTopic = subscribeTopic("anilist", refresh);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pageshow", onPageShow);
    return () => {
      unsubscribeOpen();
      unsubscribeTopic();
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pageshow", onPageShow);
    };
  }, [refreshAnilist]);

  const selectedPlayer = usePlayerStore((s) => s.selectedPlayer);
  const availablePlayers = usePlayerStore((s) => s.availablePlayers);
  const playlist = usePlayerStore((s) => s.playlist);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const skipSeconds = usePlayerStore((s) => s.skipSeconds);
  const theme = usePlayerStore((s) => s.theme);
  const keepAwake = usePlayerStore((s) => s.keepAwake);
  const mediaSessionReady = usePlayerStore((s) => s.mediaSessionReady);
  const mediaSessionEnabled = usePlayerStore((s) => s.mediaSessionEnabled);
  const autoplay = usePlayerStore((s) => s.autoplay);
  const chapters = usePlayerStore((s) => s.chapters);
  const chapterIndex = usePlayerStore((s) => s.chapterIndex);
  const showRemaining = usePlayerStore((s) => s.showRemaining);
  const players = usePlayerStore((s) => s.players);
  const backendOnline = usePlayerStore((s) => s.backendOnline);
  const isLocal = usePlayerStore((s) => s.isLocal);

  const selectPlayer = usePlayerStore((s) => s.selectPlayer);
  const playPause = usePlayerStore((s) => s.playPause);
  const previous = usePlayerStore((s) => s.previous);
  const next = usePlayerStore((s) => s.next);
  const playlistNext = usePlayerStore((s) => s.playlistNext);
  const playlistPrevious = usePlayerStore((s) => s.playlistPrevious);
  const seekRelative = usePlayerStore((s) => s.seekRelative);
  const seekAbsolute = usePlayerStore((s) => s.seekAbsolute);
  const setVolume = usePlayerStore((s) => s.setVolume);
  const toggleMute = usePlayerStore((s) => s.toggleMute);
  const setPlaylistIndex = usePlayerStore((s) => s.setPlaylistIndex);
  const playNext = usePlayerStore((s) => s.playNext);
  const moveToEnd = usePlayerStore((s) => s.moveToEnd);
  const playNextMany = usePlayerStore((s) => s.playNextMany);
  const moveToEndMany = usePlayerStore((s) => s.moveToEndMany);
  const removeMany = usePlayerStore((s) => s.removeMany);
  const insertSection = usePlayerStore((s) => s.insertSection);
  const reorderMany = usePlayerStore((s) => s.reorderMany);
  const [playlistSelecting, setPlaylistSelecting] = useState(false);
  const [playlistSelectedIds, setPlaylistSelectedIds] = useState<string[]>([]);
  const [selectionClearEpoch, setSelectionClearEpoch] = useState(0);
  const addToPlaylist = usePlayerStore((s) => s.addToPlaylist);
  const removeFromPlaylist = usePlayerStore((s) => s.removeFromPlaylist);
  const updatePlaylistItem = usePlayerStore((s) => s.updatePlaylistItem);
  const setSkipSeconds = usePlayerStore((s) => s.setSkipSeconds);
  const setTheme = usePlayerStore((s) => s.setTheme);
  const setKeepAwake = usePlayerStore((s) => s.setKeepAwake);
  const setMediaSessionEnabled = usePlayerStore((s) => s.setMediaSessionEnabled);
  const setAutoplay = usePlayerStore((s) => s.setAutoplay);
  const toggleRemaining = usePlayerStore((s) => s.toggleRemaining);

  const liveRuntime = players[selectedPlayer] ?? {
    status: "Stopped" as const,
    position: 0,
    volume: 0.7,
    muted: false,
    thumbnail: undefined as string | undefined,
  };
  const track = getActiveTrack({ selectedPlayer, playlist, currentIndex, players });
  const audioRef = useMediaSession();

  useThemeEffect(theme);
  useWakeLock(keepAwake);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    const stored = readStoredTheme();
    if (stored !== usePlayerStore.getState().theme) setTheme(stored);
  }, [setTheme]);


  useEffect(() => {
    return startPlayerBackendSync();
  }, []);

  // The backend ignores a release from the host UI.
  useEffect(() => {
    if (isLocal) return;
    const onPageHide = () => {
      if (!holdPendingRef.current) {
        const sync = anilistSyncRef.current;
        writeHoldMemory({ held: sync?.heldHere ?? false, offEpoch: sync?.offEpoch ?? 0 });
      }
      navigator.sendBeacon(anilistReleaseUrl());
    };
    window.addEventListener("pagehide", onPageHide);
    return () => window.removeEventListener("pagehide", onPageHide);
  }, [isLocal]);

  const removeItems = useCallback(
    (ids: string[]) => {
      removeMany(ids);
      toast(ids.length === 1 ? "Removed from playlist" : `Removed ${ids.length} items`);
      setSelectionClearEpoch((e) => e + 1);
    },
    [removeMany],
  );

  const deleteSelected = useCallback(() => {
    if (playlistSelectedIds.length === 0) return;
    if (playlistSelectedIds.length === 1) {
      removeItems(playlistSelectedIds);
      return;
    }
    setPendingDeleteIds(playlistSelectedIds);
  }, [playlistSelectedIds, removeItems]);

  useEffect(() => {
    let lastSpaceAt = 0;
    const onKey = (event: KeyboardEvent) => {
      // Ignore key-repeat (holding space) and focused form/controls —
      // otherwise Space both activates a focused <button> *and* playPause().
      if (event.repeat || !backendOnline) return;
      const target = event.target as HTMLElement | null;
      // Delete only conflicts with text entry, not with a focused row or button.
      if (event.key === "Delete" && playlistSelecting && !isTextEntry(target)) {
        event.preventDefault();
        deleteSelected();
        return;
      }
      if (target) {
        const tag = target.tagName;
        if (
          tag === "INPUT" ||
          tag === "TEXTAREA" ||
          tag === "SELECT" ||
          tag === "BUTTON" ||
          tag === "A" ||
          target.isContentEditable ||
          target.closest("button, a, input, textarea, select, [role='button'], [role='menuitem']")
        ) {
          return;
        }
      }
      if (event.code === "Space" || event.key === " ") {
        // Debounce: rapid Space + flaky extensions has taken tabs down before
        const now = Date.now();
        if (now - lastSpaceAt < 250) return;
        lastSpaceAt = now;
        event.preventDefault();
        playPause();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        seekRelative(-skipSeconds);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        seekRelative(skipSeconds);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        const vol = usePlayerStore.getState().players[
          usePlayerStore.getState().selectedPlayer
        ]?.volume ?? 0.7;
        setVolume(Math.min(1, vol + 0.05));
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        const vol = usePlayerStore.getState().players[
          usePlayerStore.getState().selectedPlayer
        ]?.volume ?? 0.7;
        setVolume(Math.max(0, vol - 0.05));
      } else if (event.key === "n" || event.key === "N") {
        next();
      } else if (event.key === "p" || event.key === "P") {
        previous();
      } else if (event.key === "m" || event.key === "M") {
        toggleMute();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    playPause,
    seekRelative,
    skipSeconds,
    setVolume,
    next,
    previous,
    toggleMute,
    playlistSelecting,
    deleteSelected,
    backendOnline,
  ]);

  const statuses = useMemo(() => {
    const out: Record<string, string> = {};
    for (const id of availablePlayers) {
      out[id] = players[id]?.status ?? "Stopped";
    }
    if (!out[selectedPlayer]) {
      out[selectedPlayer] = players[selectedPlayer]?.status ?? "Stopped";
    }
    return out;
  }, [availablePlayers, players, selectedPlayer]);

  const currentId = playlist[currentIndex]?.id ?? null;

  // Prevent Chromium from navigating when a video file is dropped on the page
  useEffect(() => {
    const block = (e: DragEvent) => {
      if (e.dataTransfer?.types?.includes("Files")) {
        e.preventDefault();
      }
    };
    window.addEventListener("dragover", block);
    window.addEventListener("drop", block);
    return () => {
      window.removeEventListener("dragover", block);
      window.removeEventListener("drop", block);
    };
  }, []);

  useEffect(() => {
    if (!isLocal) return;
    void playerctlApi.lanStatus().then(
      (s) => setLanRunning(!!s?.running),
      () => {},
    );
  }, [isLocal]);

  // Local UI: room dropdown from syncplay.ini roomList
  useEffect(() => {
    if (!isLocal) return;
    const loadRooms = () => {
      void playerctlApi.syncplayRooms().then(
        (r) => {
          if (Array.isArray(r?.rooms)) {
            setRoomList(r.rooms);
          }
        },
        () => {},
      );
    };
    loadRooms();
    const rid = window.setInterval(loadRooms, 60000);
    return () => window.clearInterval(rid);
  }, [isLocal]);

  // Local UI: room users + log, streamed when possible, else polled
  useEffect(() => {
    if (!isLocal) return;
    let cancelled = false;
    let intervalId: number | undefined;
    const apply = (r: RoomPayload | undefined) => {
      if (cancelled || !r?.ok) return;
      setRoomUsers(Array.isArray(r.users) ? r.users : []);
      setRoomLog(Array.isArray(r.log) ? r.log : []);
      if (!roomEditing && typeof r.room === "string") {
        setRoomName(r.room);
      }
    };
    const tick = () => {
      void playerctlApi.room(80).then(apply, () => {});
    };
    const syncPolling = () => {
      const streamed = isStreamOpen() && streamHasTopic("room");
      if (streamed && intervalId !== undefined) {
        window.clearInterval(intervalId);
        intervalId = undefined;
      } else if (!streamed && intervalId === undefined) {
        intervalId = window.setInterval(tick, 3000);
      }
    };
    // Unconditional: a snapshot streamed before this effect subscribed is lost,
    // and the backend does not resend an unchanged room.
    tick();
    syncPolling();
    const unsubscribeTopic = subscribeTopic("room", (data) =>
      apply(data as RoomPayload),
    );
    const unsubscribeOpen = subscribeOpen(syncPolling);
    return () => {
      cancelled = true;
      unsubscribeTopic();
      unsubscribeOpen();
      window.clearInterval(intervalId);
    };
  }, [isLocal, roomEditing]);


  return (
    <>
      <div
        inert={!backendOnline}
        className={
          isLocal
            ? "mx-auto grid min-h-dvh w-full min-w-0 max-w-6xl grid-cols-1 md:h-dvh md:max-h-dvh md:grid-cols-12 md:overflow-hidden"
            : "mx-auto grid min-h-dvh w-full min-w-0 max-w-6xl grid-cols-1 pb-[5.75rem] md:h-dvh md:max-h-dvh md:grid-cols-12 md:overflow-hidden md:pb-0"
        }
      >
        {!isLocal ? (
          <audio ref={audioRef} className="hidden" playsInline loop preload="auto" />
        ) : null}

        <section
          className={
            isLocal
              ? "flex min-w-0 flex-col gap-6 px-4 pb-6 pt-safe md:col-span-5 md:min-h-0 md:max-h-dvh md:overflow-hidden md:px-6 md:pb-4"
              : "flex min-w-0 flex-col gap-6 px-4 pb-6 pt-safe md:col-span-5 md:min-h-0 md:max-h-[calc(100dvh-5.75rem)] md:overflow-hidden md:px-6 md:pb-4"
          }
        >
          <header className="flex shrink-0 items-center justify-between gap-3">
            <div>
              <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
                Remote
              </p>
              <h1 className="text-xl font-semibold tracking-tight">PlayerCTL</h1>
            </div>
            <div className="flex items-center gap-2">
              <PlayerSwitcher
                value={selectedPlayer as PlayerId}
                players={availablePlayers}
                statuses={statuses}
                onChange={selectPlayer}
              />
              <AnilistPill
                loggedIn={anilistLoggedIn}
                username={anilistAccountName}
                sync={anilistSyncState}
                notice={anilistNotice}
                onChanged={() => void refreshAnilist()}
                onOpenSettings={() => setSettingsOpen(true)}
              />
              <Button
                type="button"
                variant="secondary"
                size="icon"
                aria-label="Settings"
                onClick={() => setSettingsOpen(true)}
              >
                <Settings className="size-4" />
              </Button>
            </div>
          </header>

          {isLocal ? (
            <div className="flex min-h-0 flex-1 flex-col gap-4">
              <div className="flex shrink-0 flex-col gap-2">
                <p className="text-xs text-muted-foreground">
                  Local mode — control playback in mpv
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <label className="text-xs text-muted-foreground">Room</label>
                  <select
                    className="min-w-[10rem] flex-1 rounded-md border border-border bg-background px-2 py-1 font-mono text-sm"
                    value={roomName || ""}
                    onFocus={() => setRoomEditing(true)}
                    onChange={(e) => {
                      const v = e.target.value;
                      setRoomEditing(true);
                      setRoomName(v);
                      void playerctlApi
                        .setSyncplayRoom(v)
                        .then((r) => {
                          if (r?.ok && typeof r.room === "string") {
                            setRoomName(r.room);
                            // Keep list complete after join
                            setRoomList((prev) =>
                              r.room && !prev.includes(r.room)
                                ? [...prev, r.room]
                                : prev,
                            );
                          }
                        })
                        .finally(() => setRoomEditing(false));
                    }}
                    onBlur={() => {
                      // Delay so onChange can finish before poll resumes overwriting
                      window.setTimeout(() => setRoomEditing(false), 500);
                    }}
                  >
                    <option value="">(offline)</option>
                    {roomList.map((r) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                    {roomName && !roomList.includes(roomName) ? (
                      <option value={roomName}>{roomName}</option>
                    ) : null}
                  </select>
                  <button
                    type="button"
                    aria-pressed={lanRunning}
                    className={
                      lanRunning
                        ? "inline-flex items-center gap-1.5 rounded-md border border-playing/60 bg-playing/15 px-2 py-1 text-xs font-semibold text-playing"
                        : "inline-flex items-center gap-1.5 rounded-md border border-border bg-secondary px-2 py-1 text-xs font-medium"
                    }
                    onClick={() => {
                      void playerctlApi.lanStatus().then((s) => {
                        const on = !!s?.running;
                        void playerctlApi.setLan(!on).then((r) => {
                          if (r?.ok) {
                            setLanRunning(!!r.running);
                          } else {
                            setLanRunning(false);
                          }
                        });
                      });
                    }}
                  >
                    {lanRunning ? (
                      <span className="size-1.5 animate-pulse rounded-full bg-playing" aria-hidden />
                    ) : null}
                    {lanRunning ? "LAN :8080 on" : "LAN :8080 off"}
                  </button>
                </div>
              </div>
              <div className="shrink-0 rounded-xl border border-border bg-secondary/40 p-4">
                <h3 className="mb-2 text-sm font-medium">
                  Users in room
                  <span className="ml-2 font-mono text-xs font-normal opacity-70">
                    {roomUsers.length}
                  </span>
                </h3>
                {roomUsers.length === 0 ? (
                  <p className="text-xs text-muted-foreground">No peers yet (or still connecting).</p>
                ) : (
                  <ul className="space-y-2">
                    {roomUsers.map((u) => (
                      <li
                        key={u.name}
                        className="flex flex-col gap-0.5 rounded-lg bg-background/60 px-2.5 py-1.5 text-sm"
                      >
                        <div className="flex items-center gap-2">
                          <span className="font-medium">
                            {u.name}
                            {u.is_self ? (
                              <span className="ml-1 text-xs font-normal text-muted-foreground">
                                (you)
                              </span>
                            ) : null}
                          </span>
                          {u.file_size ? (
                            <span
                              className={cn(
                                "ml-auto shrink-0 font-mono text-xs",
                                u.size_matches === false
                                  ? "text-destructive"
                                  : "text-muted-foreground",
                              )}
                              title={`${u.file_size.toLocaleString()} bytes`}
                            >
                              {formatFileSize(u.file_size)}
                            </span>
                          ) : null}
                        </div>
                        <span
                          className="truncate font-mono text-xs text-muted-foreground"
                          title={u.file ?? undefined}
                        >
                          <span
                            className={u.file_matches === false ? "text-destructive" : undefined}
                          >
                            {u.file || "—"}
                          </span>
                          {u.paused === true
                            ? " · paused"
                            : u.paused === false
                              ? " · playing"
                              : ""}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <AnilistAccounts />
              <div className="flex min-h-0 flex-1 flex-col rounded-xl border border-border bg-secondary/40 p-4">
                <h3 className="mb-2 shrink-0 text-sm font-medium">Log</h3>
                <pre
                  ref={roomLogRef}
                  className="min-h-0 flex-1 overflow-y-auto whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-muted-foreground">
                  {roomLog.length ? roomLog.join("\n") : "—"}
                </pre>
              </div>
            </div>
          ) : (
            <NowPlaying
              track={track}
              thumbnail={
                isLocal
                  ? undefined
                  : liveRuntime.thumbnail ||
                    playerctlApi.pendingThumb(selectedPlayer)
              }
              status={liveRuntime.status}
              volume={liveRuntime.volume}
              muted={liveRuntime.muted}
              showRemaining={showRemaining}
              selectedPlayer={selectedPlayer}
              onSeek={seekAbsolute}
              onVolume={setVolume}
              onToggleMute={toggleMute}
              onToggleRemaining={toggleRemaining}
            />
          )}
        </section>

        <section
          data-playlist-root
          className={
            isLocal
              ? "flex flex-col px-4 pb-4 pt-0 [overflow-anchor:none] md:col-span-7 md:min-h-0 md:max-h-dvh md:overflow-y-auto md:overscroll-contain md:border-l md:border-border md:px-6 md:pb-4 md:pt-0"
              : "flex flex-col px-4 pb-4 pt-0 [overflow-anchor:none] md:col-span-7 md:min-h-0 md:max-h-[calc(100dvh-5.75rem)] md:overflow-y-auto md:overscroll-contain md:border-l md:border-border md:px-6 md:pb-4 md:pt-0"
          }
        >
          {/*
            Top padding lives ON the sticky header (not the scroll section).
            Section pt-* left a gap above sticky top-0 so rows scrolled through
            and stayed visible above the title/Add chrome.
          */}
          <div className="sticky top-0 z-20 -mx-4 mb-3 flex items-end justify-between gap-2 border-b border-border/40 bg-background px-4 pt-4 pb-2.5 md:-mx-6 md:px-6 md:pt-4">
            <div className="min-w-0 flex-1">
              <h2 className="text-base font-medium tracking-tight text-muted-foreground">
                Syncplay Playlist
                <span className="ml-2 font-mono text-sm font-normal tabular-nums opacity-80">
                  {playlist.length}
                </span>
              </h2>
            </div>
            {playlistSelecting ? (
              <div
                className="flex shrink-0 flex-wrap items-center justify-end gap-1.5"
                data-playlist-selection-actions
              >
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={playlistSelectedIds.length === 0}
                  onClick={() => {
                    const n = playlistSelectedIds.length;
                    const paths = playlist.map((it) => it.source);
                    const indices = playlistSelectedIds
                      .map((id) => playlist.findIndex((it) => it.id === id))
                      .filter((i) => i >= 0);
                    const queue = isQueueAboveSeparatorActionMany(indices, paths);
                    playNextMany(playlistSelectedIds);
                    toast(
                      n === 1
                        ? queue
                          ? "Queued"
                          : "Play next"
                        : queue
                          ? `Queued ${n}`
                          : `${n} play next`,
                    );
                    setSelectionClearEpoch((e) => e + 1);
                  }}
                >
                  <ListPlus className="size-4" />
                  {(() => {
                    const paths = playlist.map((it) => it.source);
                    const indices = playlistSelectedIds
                      .map((id) => playlist.findIndex((it) => it.id === id))
                      .filter((i) => i >= 0);
                    return isQueueAboveSeparatorActionMany(indices, paths)
                      ? "Queue"
                      : "Next";
                  })()}
                  {playlistSelectedIds.length > 0 ? (
                    <span className="font-mono text-xs tabular-nums opacity-70">
                      {playlistSelectedIds.length}
                    </span>
                  ) : null}
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={playlistSelectedIds.length === 0}
                  onClick={() => setGroupOpen(true)}
                >
                  <Group className="size-4" />
                  Group
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  className="text-destructive hover:text-destructive"
                  disabled={playlistSelectedIds.length === 0}
                  onClick={deleteSelected}
                  title="Delete selected (Del)"
                >
                  <Trash2 className="size-4" />
                  Delete
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => setSelectionClearEpoch((e) => e + 1)}
                  aria-label="Clear selection"
                >
                  <X className="size-4" />
                  Clear
                </Button>
              </div>
            ) : (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                className="shrink-0"
                onClick={() => setAddOpen(true)}
              >
                <Plus className="size-4" />
                Add
              </Button>
            )}
          </div>
          {pendingDeleteIds ? (
            <ConfirmDialog
              title={`Remove ${pendingDeleteIds.length} items?`}
              message="The selected items are removed from the playlist."
              confirmLabel="Remove"
              onConfirm={() => removeItems(pendingDeleteIds)}
              onClose={() => setPendingDeleteIds(null)}
            />
          ) : null}
          {groupOpen ? (
            <MarkerDialog
              title="Group selection"
              description="Moves the selected rows together into a new section with this name."
              allowSeparator={false}
              onClose={() => setGroupOpen(false)}
              onSave={(name) => {
                if (!insertSection(name, playlistSelectedIds)) {
                  toast.error("Only separators and markers are selected");
                  return;
                }
                setSelectionClearEpoch((e) => e + 1);
              }}
            />
          ) : null}
          <Playlist
            items={playlist}
            currentId={currentId}
            playing={
              (selectedPlayer === "mpv" || selectedPlayer.startsWith("mpv")) &&
              liveRuntime.status === "Playing"
            }
            onPlay={(index) => {
              setPlaylistIndex(index);
              if (typeof navigator !== "undefined" && "vibrate" in navigator) {
                navigator.vibrate(10);
              }
            }}
            onRemove={(id) => {
              removeFromPlaylist(id);
              toast("Removed from playlist");
            }}
            onPlayNext={(id) => {
              const paths = playlist.map((it) => it.source);
              const idx = playlist.findIndex((it) => it.id === id);
              const queue = isQueueAboveSeparatorAction(idx, paths);
              playNext(id);
              toast(queue ? "Queued" : "Play next");
            }}
            onMoveToEnd={(id) => {
              moveToEnd(id);
              toast("Moved to end");
            }}
            onPlayNextMany={playNextMany}
            onMoveToEndMany={moveToEndMany}
            onRemoveMany={removeMany}
            onReorderMany={reorderMany}
            selectionClearEpoch={selectionClearEpoch}
            onSelectionChange={useCallback(
              ({ selecting, selectedIds }: { selecting: boolean; selectedIds: string[] }) => {
                setPlaylistSelecting(selecting);
                setPlaylistSelectedIds(selectedIds);
              },
              [],
            )}
            onUpdateItem={(id, next) => {
              updatePlaylistItem(id, next);
              toast("Updated");
            }}
            anilistUsername={anilistUsername}
            anilistLoggedIn={anilistLoggedIn}
            onAddPath={(path) => Boolean(addToPlaylist(path))}
          />
        </section>

        <AddSheet
          open={addOpen}
          onOpenChange={setAddOpen}
          onAdd={(value) => addToPlaylist(value)}
          anilistUsername={anilistUsername}
          anilistLoggedIn={anilistLoggedIn}
        />
        <SettingsSheet
          open={settingsOpen}
          onOpenChange={setSettingsOpen}
          theme={theme}
          skipSeconds={skipSeconds}
          keepAwake={keepAwake}
          mediaSessionEnabled={mediaSessionEnabled}
          mediaSessionReady={mediaSessionReady}
          autoplay={autoplay}
          onTheme={setTheme}
          onSkip={setSkipSeconds}
          onKeepAwake={setKeepAwake}
          onMediaSessionEnabled={setMediaSessionEnabled}
          onAutoplay={setAutoplay}
          anilistUsername={anilistUsername}
          anilistLoggedIn={anilistLoggedIn}
          anilistNotice={anilistNotice}
          onAnilistUsername={(v) => {
            setAnilistUsername(v);
            try {
              if (v) localStorage.setItem(ANILIST_USER_KEY, v);
              else localStorage.removeItem(ANILIST_USER_KEY);
            } catch {
              /* ignore */
            }
          }}
          onAnilistAuthChange={({ loggedIn, username }) => {
            setAnilistLoggedIn(loggedIn);
            writeAnilistLoggedIn(loggedIn);
            if (username) rememberAnilistUsername(username);
            void refreshAnilist();
          }}
        />

        {/* Transport only for remote browser clients — desktop/local uses mpv */}
        {!isLocal ? (
          <div
            className="fixed inset-x-0 bottom-0 z-50 border-t border-border bg-background pb-safe"
            style={{ transform: "translateZ(0)" }}
          >
            <div className="flex w-full justify-center px-4 py-2.5">
              <Transport
                status={liveRuntime.status}
                skipSeconds={skipSeconds}
                disabled={!track}
                previousLabel={
                  chapters.length > 0 && (chapterIndex == null || chapterIndex > 0)
                    ? "Previous chapter"
                    : "Previous playlist item"
                }
                nextLabel={
                  chapters.length > 0 &&
                  (chapterIndex == null || chapterIndex < chapters.length - 1)
                    ? "Next chapter"
                    : "Next playlist item"
                }
                onPlayPause={playPause}
                onPrevious={previous}
                onNext={next}
                onPlaylistPrevious={playlistPrevious}
                onPlaylistNext={playlistNext}
                onSkipBack={() => seekRelative(-skipSeconds)}
                onSkipForward={() => seekRelative(skipSeconds)}
              />
            </div>
          </div>
        ) : null}
      </div>
      {!backendOnline ? <ConnectionOverlay /> : null}
    </>
  );
}
