import { create, type StoreApi } from "zustand";
import { konkikaiApi } from "./api";
import { streamHasTopic } from "./event-stream";
import { clamp } from "./format";
import { isPlaylistSeparator, moveWithSections, wrapInSection } from "./playlist-markers";
import {
  insertPath,
  listedPathIndex,
  moveRow,
  moveRowsTo,
  moveRowsToEnd,
  nextEpisodeInsertIndex,
  playRowsNext,
  removeRows,
  renameSection,
  reorderRows,
  replacePath,
  restoreRows,
  rowIndices,
  type PathAdd,
  type RemovedRow,
  type RowsMove,
} from "./playlist-edits";
import {
  filterReachablePlayers,
  looksLikeOurMediaSession,
  pickSelectedPlayer,
} from "./player-discovery";
import { loadPersistedSettings, persistSettings } from "./persisted-settings";
import { parseAnilistTitleLanguage, type AnilistTitleLanguage } from "./anilist-title-language";
import { chapterIndexAt, type Chapter } from "./chapters";
import {
  emptyRuntime,
  ensureRuntime,
  getDisplayPosition,
  isMpvPlayer,
  patchRuntime,
  type PlayerRuntime,
} from "./player-runtime";
import { enrichPlaylistTitles, forgetParsedTitle } from "./playlist-titles";
import {
  grantLocalTrust,
  grantPlaylistIndexTrust,
  grantVolumeTrust,
  LOCAL_TRUST_MS,
} from "./local-trust";
import {
  applyChapterListPayload,
  applyChapterPayload,
  applyPlaylistPayload,
  applyStatusPayload,
  notePollFailure,
  notePollSuccess,
  statusRequests,
} from "./server-samples";

import { PLAYERS, PREFERRED_PLAYERS } from "./library";
import { parseSwipeAction, type SwipeActionId, type SwipeDirection } from "./swipe-actions";
import type { MediaItem, PlaybackStatus, SkipSeconds, ThemePreference } from "./types";

export interface PlayerStoreState {
  selectedPlayer: string;
  availablePlayers: string[];
  playlist: MediaItem[];
  /** Raw Syncplay paths (same order as playlist). */
  playlistPaths: string[];
  currentIndex: number;
  skipSeconds: SkipSeconds;
  theme: ThemePreference;
  keepAwake: boolean;
  mediaSessionReady: boolean;
  /** When false, silent-audio / Media Session is not started (saves battery). */
  mediaSessionEnabled: boolean;
  showRemaining: boolean;
  /** Action of a left / right swipe on a playlist row; per browser. */
  swipeLeft: SwipeActionId;
  swipeRight: SwipeActionId;
  /** Name shown for playlist rows matched on AniList; per browser. */
  anilistTitleLanguage: AnilistTitleLanguage;
  /** Backend reachable; false after consecutive poll failures. */
  backendOnline: boolean;
  /**
   * True only when the page was loaded via the loopback listener.
   * Set once from /api/capabilities; LAN clients never get true.
   */
  isLocal: boolean;
  /**
   * Shared server setting: Syncplay autoplay (virtual ready client on the server).
   * Not persisted in the browser — refreshed from playlist/status polls.
   */
  autoplay: boolean;
  /** mpv chapter markers for the current file (empty when unavailable). */
  chapters: Chapter[];
  /** Current mpv chapter index, or null if unknown / no chapters. */
  chapterIndex: number | null;
  /** mpv `path` the chapters list belongs to — drop markers when it changes. */
  chaptersPath: string | null;
  players: Record<string, PlayerRuntime>;
  /** Playlist filter query; not persisted. */
  playlistFilter: string;
  /** Whether the playlist filter input is shown. */
  playlistFilterOpen: boolean;
  /** Incremented by `openPlaylistFilter` so the input focuses and selects its text. */
  playlistFilterFocusEpoch: number;
  /** Whether the playlist help sheet is shown. */
  playlistHelpOpen: boolean;

  selectPlayer: (id: string) => void;
  playPause: () => void;
  play: () => void;
  pause: () => void;
  previous: () => void;
  next: () => void;
  /** Always previous playlist item (ignore chapters). */
  playlistPrevious: () => void;
  /** Always next playlist item (ignore chapters). */
  playlistNext: () => void;
  seekRelative: (delta: number) => void;
  seekAbsolute: (seconds: number) => void;
  setVolume: (value: number) => void;
  toggleMute: () => void;
  setPlaylistIndex: (index: number) => void;
  reorderPlaylist: (from: number, to: number) => void;
  /**
   * Play next / queue: insert after the playing row, or — when the item is at
   * or below a separator (10+ leading '-') — park just above that separator.
   * Items already above the separator always use true play-next.
   */
  playNext: (id: string) => void;
  /** Move item to the end of the Syncplay playlist. */
  moveToEnd: (id: string) => void;
  /**
   * Bulk play next / queue: same rules as playNext — park above the separator
   * only when some selection sits at/below it; otherwise after the playing row.
   */
  playNextMany: (ids: string[]) => void;
  /** Bulk: move selected ids to the end, preserving relative order. */
  moveToEndMany: (ids: string[]) => void;
  /** Bulk: remove selected ids in one playlist write. Returns the removed rows, for Undo. */
  removeMany: (ids: string[]) => RemovedRow[] | null;
  /** Undo of `removeMany`: re-insert the rows at their former indices. */
  restoreRows: (rows: RemovedRow[]) => void;
  /**
   * Bulk: move selected ids as one block.
   * `to` is the destination index in the list *after* the selected rows are
   * removed (0 = before first remaining item).
   */
  reorderMany: (ids: string[], to: number) => void;
  /**
   * Wrap the selected rows in a new section named `name`, moved to the first
   * selected row, or insert an empty section in front of index `at`.
   * Returns false when nothing was changed.
   */
  insertSection: (name: string, ids: string[], at?: number) => boolean;
  /**
   * Move rows that include whole sections as one block, `to` counted as for
   * `reorderMany`, adding the closing markers that keep every section's rows.
   */
  moveWithSections: (ids: string[], to: number) => void;
  addToPlaylist: (input: string) => MediaItem | null;
  /** Insert path at index (clamped). Basename-only for local files is caller's job. */
  insertIntoPlaylist: (index: number, input: string) => MediaItem | null;
  /** Insert path at index (clamped), or move the row already holding it there instead. */
  placeInPlaylist: (index: number, input: string) => PathAdd;
  /**
   * Add the next episode of row `id` below it, or at the end when that row was already played.
   * Below the row, an episode already in the playlist is moved there instead.
   */
  addAfterRow: (id: string, input: string) => PathAdd;
  removeFromPlaylist: (id: string) => void;
  /** Replace original playlist line (id) with a new raw string. */
  updatePlaylistItem: (id: string, nextRaw: string) => void;
  /**
   * Rename the section starting at row `id`, in its start and closing marker.
   * Returns false when nothing was changed.
   */
  renameSection: (id: string, name: string) => boolean;
  setSkipSeconds: (value: SkipSeconds) => void;
  setTheme: (theme: ThemePreference) => void;
  setKeepAwake: (value: boolean) => void;
  toggleRemaining: () => void;
  setSwipeAction: (direction: SwipeDirection, action: SwipeActionId) => void;
  setAnilistTitleLanguage: (language: AnilistTitleLanguage) => void;
  tick: () => void;
  setMediaSessionReady: (value: boolean) => void;
  setMediaSessionEnabled: (value: boolean) => void;
  /** Toggle shared Syncplay autoplay on the server (optimistic + confirm). */
  setAutoplay: (value: boolean) => void;
  refreshChapters: () => Promise<void>;
  refreshSelected: () => Promise<void>;
  refreshPlayers: () => Promise<void>;
  refreshPlaylist: () => Promise<void>;
  /** Show the playlist filter input and focus it. */
  openPlaylistFilter: () => void;
  /** Set the playlist filter query. */
  setPlaylistFilter: (query: string) => void;
  /** Clear the playlist filter query and hide its input. */
  closePlaylistFilter: () => void;
  openPlaylistHelp: () => void;
  closePlaylistHelp: () => void;
}

const persisted = loadPersistedSettings();

/** Monotonic id so stale chapter-seek responses cannot rewind the UI. */
let chapterSeekSeq = 0;
let playlistInFlight = false;
let playersInFlight = false;

/** Apply a block move and send it to Syncplay. */
function applyRowsMove(move: RowsMove | null): void {
  if (!move) return;
  usePlayerStore.setState(move.next);
  void konkikaiApi.applySyncplayPlaylistOps([
    { op: "move_paths", paths: move.paths, to: move.to },
  ]);
}

function refreshSelectedAfterTrust(): void {
  window.setTimeout(() => void usePlayerStore.getState().refreshSelected(), LOCAL_TRUST_MS + 50);
}

/** Runtime patch that moves the playback clock to `position`, playing on if it was. */
function atPosition(position: number) {
  return (r: PlayerRuntime): Partial<PlayerRuntime> => ({
    position,
    basePosition: position,
    startedAt: r.status === "Playing" ? Date.now() : null,
  });
}

/** Optimistically show `status` for the selected player, then send `command`. */
function sendPlaybackStatus(
  status: PlaybackStatus,
  command: (id: string) => Promise<unknown>,
): void {
  const state = usePlayerStore.getState();
  const id = state.selectedPlayer;
  const position = getDisplayPosition(state);
  grantLocalTrust();
  usePlayerStore.setState((s) =>
    patchRuntime(s.players, id, () => ({
      status,
      position,
      basePosition: position,
      startedAt: status === "Playing" ? Date.now() : null,
    })),
  );
  void command(id).finally(refreshSelectedAfterTrust);
}

/** Optimistically move the selected player to `position`, then send `command`. */
function sendSeek(position: number, command: (id: string) => Promise<unknown>): void {
  const id = usePlayerStore.getState().selectedPlayer;
  grantLocalTrust();
  usePlayerStore.setState((s) => patchRuntime(s.players, id, atPosition(position)));
  void command(id).finally(refreshSelectedAfterTrust);
}

function seekToChapter(id: string, target: Chapter): void {
  // Optimistic UI first so double-taps can chain without waiting for poll.
  const seq = ++chapterSeekSeq;
  grantLocalTrust(LOCAL_TRUST_MS + 500);
  usePlayerStore.setState((s) => ({
    chapterIndex: target.index,
    ...patchRuntime(s.players, id, atPosition(target.time)),
  }));
  // Absolute chapter index (not delta) so concurrent taps do not race.
  void konkikaiApi.mpvSetChapter({ index: target.index }).then(
    (res) => {
      if (seq !== chapterSeekSeq) return;
      applyChapterPayload(usePlayerStore, res);
      refreshSelectedAfterTrust();
    },
    () => {
      if (seq !== chapterSeekSeq) return;
      void usePlayerStore.getState().refreshChapters();
    },
  );
}

function jumpToPlaylistIndex(index: number): void {
  const paths = usePlayerStore.getState().playlistPaths;
  const path = paths[index];
  // Separators are barriers, not playable rows — never select them.
  if (path != null && isPlaylistSeparator(path)) return;
  grantPlaylistIndexTrust(index);
  usePlayerStore.setState({
    currentIndex: index,
    selectedPlayer: "mpv",
    chapters: [],
    chapterIndex: null,
    chaptersPath: null,
  });
  void konkikaiApi.setSyncplayIndex(index).finally(() => {
    const state = usePlayerStore.getState();
    void state.refreshSelected();
    void state.refreshPlaylist();
    void state.refreshChapters();
  });
}

/** Previous or next playlist item for mpv (wrapping around), else track of the player. */
function stepPlaylist(delta: 1 | -1): void {
  const state = usePlayerStore.getState();
  const id = state.selectedPlayer;
  if (!isMpvPlayer(id)) {
    const command = delta < 0 ? konkikaiApi.previous : konkikaiApi.next;
    void command(id).then(() => usePlayerStore.getState().refreshSelected());
    return;
  }
  const length = state.playlistPaths.length;
  if (length === 0) return;
  // Walk until a non-separator (or give up after a full loop).
  let idx = state.currentIndex;
  for (let n = 0; n < length; n++) {
    idx = (idx + delta + length) % length;
    const path = state.playlistPaths[idx];
    if (path != null && !isPlaylistSeparator(path)) {
      jumpToPlaylistIndex(idx);
      return;
    }
  }
}

/** Previous or next mpv chapter, past the first or last one the playlist item. */
function stepTrack(delta: 1 | -1): void {
  const state = usePlayerStore.getState();
  const id = state.selectedPlayer;
  const { chapters } = state;
  if (isMpvPlayer(id) && chapters.length > 0) {
    const idx =
      state.chapterIndex != null && state.chapterIndex >= 0
        ? state.chapterIndex
        : chapterIndexAt(getDisplayPosition(state), chapters);
    const target = chapters[idx + delta];
    if (target) {
      seekToChapter(id, target);
      return;
    }
  }
  stepPlaylist(delta);
}

export type PlayerStoreApi = StoreApi<PlayerStoreState>;

export const usePlayerStore = create<PlayerStoreState>((set, get) => ({
  selectedPlayer: persisted.selectedPlayer ?? "mpv",
  availablePlayers: PREFERRED_PLAYERS.slice(),
  playlist: [],
  playlistPaths: [],
  currentIndex: 0,
  skipSeconds: persisted.skipSeconds ?? 10,
  theme: persisted.theme ?? "system",
  keepAwake: persisted.keepAwake ?? false,
  mediaSessionReady: false,
  mediaSessionEnabled: persisted.mediaSessionEnabled ?? true,
  showRemaining: persisted.showRemaining ?? false,
  swipeLeft: parseSwipeAction(persisted.swipeLeft, "left"),
  swipeRight: parseSwipeAction(persisted.swipeRight, "right"),
  anilistTitleLanguage: parseAnilistTitleLanguage(persisted.anilistTitleLanguage),
  backendOnline: true,
  isLocal: false,
  autoplay: false,
  chapters: [],
  chapterIndex: null,
  chaptersPath: null,
  players: Object.fromEntries(PLAYERS.map((p) => [p.id, emptyRuntime()])) as Record<
    string,
    PlayerRuntime
  >,
  playlistFilter: "",
  playlistFilterOpen: false,
  playlistFilterFocusEpoch: 0,
  playlistHelpOpen: false,

  selectPlayer: (id) => {
    set((s) => ({
      selectedPlayer: id,
      ...patchRuntime(s.players, id, (r) => ({
        thumbnail: r.thumbnail ?? konkikaiApi.pendingThumb(id),
      })),
    }));
    persistSettings({ selectedPlayer: id });
    void get().refreshSelected();
  },

  playPause: () => {
    const state = get();
    const playing = state.players[state.selectedPlayer]?.status === "Playing";
    sendPlaybackStatus(playing ? "Paused" : "Playing", (id) => konkikaiApi.playPause(id));
  },

  play: () => sendPlaybackStatus("Playing", (id) => konkikaiApi.play(id)),

  pause: () => sendPlaybackStatus("Paused", (id) => konkikaiApi.pause(id)),

  previous: () => stepTrack(-1),

  next: () => stepTrack(1),

  playlistPrevious: () => stepPlaylist(-1),

  playlistNext: () => stepPlaylist(1),

  seekRelative: (delta) => {
    const state = get();
    const dur = state.players[state.selectedPlayer]?.duration ?? 0;
    const target = getDisplayPosition(state) + delta;
    const position = dur > 0 ? clamp(target, 0, dur) : Math.max(0, target);
    sendSeek(position, (id) => konkikaiApi.seek(id, Math.trunc(delta)));
  },

  seekAbsolute: (seconds) => {
    const state = get();
    const dur = state.players[state.selectedPlayer]?.duration ?? 0;
    const position = dur > 0 ? clamp(seconds, 0, dur) : Math.max(0, seconds);
    sendSeek(position, (id) => konkikaiApi.seekAbsolute(id, Math.max(0, Math.floor(position))));
  },

  setVolume: (value) => {
    const id = get().selectedPlayer;
    const level = clamp(value, 0, 1);
    const before = get().players[id] ?? emptyRuntime();
    // Moving the slider of a natively muted player unmutes it, as in mpv's own OSC.
    const unmute = before.nativeMute && before.muted && level > 0;
    grantVolumeTrust();
    set((s) =>
      patchRuntime(s.players, id, (r) => ({
        volume: level,
        muted: r.nativeMute ? r.muted && !unmute : level <= 0,
        volumeBeforeMute: level > 0 ? level : r.volumeBeforeMute,
      })),
    );
    void konkikaiApi.setVolume(id, level);
    if (unmute) void konkikaiApi.setMute(id, false);
  },

  toggleMute: () => {
    const state = get();
    const id = state.selectedPlayer;
    const runtime = state.players[id] ?? emptyRuntime();
    if (runtime.nativeMute) {
      const muted = !runtime.muted;
      grantVolumeTrust();
      set((s) => patchRuntime(s.players, id, () => ({ muted })));
      void konkikaiApi
        .setMute(id, muted)
        .catch(() => undefined)
        .finally(() => void get().refreshSelected());
      return;
    }
    if (runtime.muted || runtime.volume <= 0) {
      const restore = runtime.volumeBeforeMute > 0 ? runtime.volumeBeforeMute : 0.7;
      get().setVolume(restore);
    } else {
      grantVolumeTrust();
      set((s) => patchRuntime(s.players, id, (r) => ({ muted: true, volumeBeforeMute: r.volume })));
      void konkikaiApi.setVolume(id, 0);
    }
  },

  setPlaylistIndex: (index) => {
    const length = get().playlistPaths.length;
    if (length === 0) return;
    jumpToPlaylistIndex(clamp(index, 0, length - 1));
  },

  reorderPlaylist: (from, to) => {
    const state = get();
    const next = moveRow(state, from, to);
    if (!next) return;
    set(next);
    void konkikaiApi.applySyncplayPlaylistOps([
      { op: "move_paths", paths: [state.playlistPaths[from]!], to },
    ]);
  },

  playNext: (id) => get().playNextMany([id]),

  moveToEnd: (id) => get().moveToEndMany([id]),

  playNextMany: (ids) => applyRowsMove(playRowsNext(get(), ids)),

  moveToEndMany: (ids) => applyRowsMove(moveRowsToEnd(get(), ids)),

  reorderMany: (ids, to) => applyRowsMove(moveRowsTo(get(), ids, to)),

  moveWithSections: (ids, to) => {
    const state = get();
    const moving = rowIndices(state, ids);
    if (moving.size === 0) return;
    const order = moveWithSections(state.playlistPaths, moving, to);
    if (order.every((e, i) => e === i)) return;
    const next = reorderRows(state, order);
    set(next);
    void konkikaiApi.setSyncplayPlaylist(next.playlistPaths);
  },

  insertSection: (name, ids, at) => {
    const state = get();
    if (!name.trim()) return false;
    const order = wrapInSection(state.playlistPaths, rowIndices(state, ids), name, at);
    if (!order) return false;
    const next = reorderRows(state, order);
    set(next);
    void konkikaiApi.setSyncplayPlaylist(next.playlistPaths);
    return true;
  },

  removeMany: (ids) => {
    const removal = removeRows(get(), ids);
    if (!removal) return null;
    removal.removed.forEach(forgetParsedTitle);
    // Hold the rebound index until the server rebinds current-by-path.
    grantPlaylistIndexTrust(removal.next.currentIndex);
    set(removal.next);
    void konkikaiApi.applySyncplayPlaylistOps([{ op: "remove", paths: removal.removed }]);
    return removal.rows;
  },

  restoreRows: (rows) => {
    const restore = restoreRows(get(), rows);
    if (!restore) return;
    grantPlaylistIndexTrust(restore.next.currentIndex);
    set(restore.next);
    // Incremental adds, not a full replace, so concurrent edits of other clients survive.
    void konkikaiApi.applySyncplayPlaylistOps(
      restore.inserted.map((row) => ({ op: "add", paths: [row.path], at: row.index })),
    );
    enrichPlaylistTitles(usePlayerStore);
  },

  addToPlaylist: (input) => {
    const state = get();
    const insertion = insertPath(state, state.playlistPaths.length, input);
    if (!insertion) return null;
    set(insertion.next);
    void konkikaiApi.applySyncplayPlaylistOps([{ op: "add", paths: [insertion.path] }]);
    enrichPlaylistTitles(usePlayerStore);
    return insertion.item;
  },

  insertIntoPlaylist: (index, input) => {
    const insertion = insertPath(get(), index, input);
    if (!insertion) return null;
    set(insertion.next);
    void konkikaiApi.setSyncplayPlaylist(insertion.next.playlistPaths);
    enrichPlaylistTitles(usePlayerStore);
    return insertion.item;
  },

  addAfterRow: (id, input) => {
    const state = get();
    const rowIndex = state.playlist.findIndex((item) => item.id === id);
    const length = state.playlistPaths.length;
    const index = nextEpisodeInsertIndex(rowIndex, state.currentIndex, length);
    if (rowIndex < 0 || index === length) return get().addToPlaylist(input) ? "added" : null;
    return get().placeInPlaylist(index, input);
  },

  placeInPlaylist: (index, input) => {
    const state = get();
    const existing = listedPathIndex(state.playlistPaths, input.trim());
    if (existing < 0) return get().insertIntoPlaylist(index, input) ? "added" : null;
    // `moveRowsTo` counts the target among the rows without the moved one.
    const to = existing < index ? index - 1 : index;
    const move = moveRowsTo(state, [state.playlist[existing]!.id], to);
    if (!move) return null;
    applyRowsMove(move);
    return "moved";
  },

  updatePlaylistItem: (id, nextRaw) => {
    const state = get();
    const index = state.playlist.findIndex((item) => item.id === id);
    if (index < 0) return;
    const trimmed = nextRaw.trim();
    if (!trimmed) {
      get().removeFromPlaylist(id);
      return;
    }
    const prevPath = state.playlistPaths[index]!;
    // Edited row must re-parse
    forgetParsedTitle(trimmed);
    forgetParsedTitle(prevPath);
    set(replacePath(state, index, trimmed));
    void konkikaiApi.applySyncplayPlaylistOps([{ op: "replace", old: prevPath, new: trimmed }]);
    enrichPlaylistTitles(usePlayerStore);
  },

  renameSection: (id, name) => {
    const rename = renameSection(get(), id, name);
    if (!rename) return false;
    set(rename.next);
    void konkikaiApi.applySyncplayPlaylistOps(rename.ops);
    return true;
  },

  removeFromPlaylist: (id) => get().removeMany([id]),

  setSkipSeconds: (value) => {
    set({ skipSeconds: value });
    persistSettings({ skipSeconds: value });
  },
  setTheme: (theme) => {
    set({ theme });
    persistSettings({ theme });
  },
  setKeepAwake: (value) => {
    set({ keepAwake: value });
    persistSettings({ keepAwake: value });
  },
  toggleRemaining: () =>
    set((s) => {
      const showRemaining = !s.showRemaining;
      persistSettings({ showRemaining });
      return { showRemaining };
    }),
  setAnilistTitleLanguage: (language) => {
    set({ anilistTitleLanguage: language });
    persistSettings({ anilistTitleLanguage: language });
  },
  setSwipeAction: (direction, action) => {
    if (direction === "left") {
      set({ swipeLeft: action });
      persistSettings({ swipeLeft: action });
    } else {
      set({ swipeRight: action });
      persistSettings({ swipeRight: action });
    }
  },
  setMediaSessionReady: (value) => set({ mediaSessionReady: value }),
  setMediaSessionEnabled: (value) => {
    set({
      mediaSessionEnabled: value,
      mediaSessionReady: value ? get().mediaSessionReady : false,
    });
    persistSettings({ mediaSessionEnabled: value });
  },

  setAutoplay: (value) => {
    const next = Boolean(value);
    const prev = get().autoplay;
    if (next === prev) return;
    // Optimistic — playlist polls will reconcile; revert on hard failure.
    set({ autoplay: next });
    void konkikaiApi.setSyncplayAutoplay(next).then(
      (res) => {
        if (res && typeof res.autoplay === "boolean") {
          set({ autoplay: res.autoplay });
        }
      },
      () => {
        set({ autoplay: prev });
      },
    );
  },

  refreshChapters: async () => {
    const id = get().selectedPlayer;
    if (!isMpvPlayer(id)) {
      if (get().chapters.length || get().chapterIndex != null || get().chaptersPath) {
        set({ chapters: [], chapterIndex: null, chaptersPath: null });
      }
      return;
    }
    try {
      const data = await konkikaiApi.mpvChapters();
      applyChapterListPayload(usePlayerStore, id, data);
    } catch {
      // Keep last good list on transient IPC blips — only clear when reported unavailable.
    }
  },

  refreshPlayers: async () => {
    if (playersInFlight) return;
    playersInFlight = true;
    try {
      const list = await konkikaiApi.players();
      const all = (Array.isArray(list) ? list : []).map((n) => String(n).trim()).filter(Boolean);
      // Drop dormant MPRIS stubs ("No player could handle this command") and
      // this page’s media-session instance (album "konkikai Remote").
      const names = await filterReachablePlayers(all);
      set((s) => {
        let players = { ...s.players };
        for (const name of names) players = ensureRuntime(players, name);
        const selected = pickSelectedPlayer(names, s.selectedPlayer);
        if (selected !== s.selectedPlayer) {
          persistSettings({ selectedPlayer: selected });
        }
        return {
          availablePlayers: names.length ? names : PREFERRED_PLAYERS.slice(),
          selectedPlayer: selected,
          players,
          backendOnline: true,
        };
      });
      notePollSuccess();
    } catch {
      notePollFailure(usePlayerStore);
    } finally {
      playersInFlight = false;
    }
  },

  refreshPlaylist: async () => {
    if (playlistInFlight) return;
    playlistInFlight = true;
    try {
      const [pl, cur] = await Promise.all([
        konkikaiApi.syncplayPlaylist(),
        konkikaiApi.syncplayCurrent(),
      ]);
      applyPlaylistPayload(usePlayerStore, {
        playlist: pl.playlist,
        current_item: cur.current_item,
        autoplay: pl.autoplay,
      });
    } catch {
      notePollFailure(usePlayerStore);
    } finally {
      playlistInFlight = false;
    }
  },

  refreshSelected: async () => {
    if (statusRequests.inFlight) {
      // Seek/play used to call refresh while a poll was in-flight → silent no-op
      // and multi-second visual lag until the next interval tick.
      statusRequests.pending = true;
      return;
    }
    statusRequests.inFlight = true;
    const id = get().selectedPlayer;
    const seq = ++statusRequests.seq;
    try {
      const snap = await konkikaiApi.status(id);
      // Tab was backgrounded / a newer poll started — drop this sample.
      if (seq !== statusRequests.seq) {
        return;
      }
      if (looksLikeOurMediaSession(snap)) {
        statusRequests.inFlight = false;
        void get().refreshPlayers();
        return;
      }
      applyStatusPayload(usePlayerStore, id, snap);
      // Keep chapter markers in lockstep with the playing file (title/path).
      if (isMpvPlayer(id) && !streamHasTopic("chapters")) {
        void get().refreshChapters();
      }
    } catch {
      notePollFailure(usePlayerStore);
    } finally {
      statusRequests.inFlight = false;
      if (statusRequests.pending) {
        statusRequests.pending = false;
        void get().refreshSelected();
      }
    }
  },

  tick: () => {
    // Intentionally empty — position is derived in the seek bar via getDisplayPosition.
  },

  openPlaylistFilter: () =>
    set((s) => ({
      playlistFilterOpen: true,
      playlistFilterFocusEpoch: s.playlistFilterFocusEpoch + 1,
    })),
  setPlaylistFilter: (query) => set({ playlistFilter: query }),
  closePlaylistFilter: () => set({ playlistFilter: "", playlistFilterOpen: false }),
  openPlaylistHelp: () => set({ playlistHelpOpen: true }),
  closePlaylistHelp: () => set({ playlistHelpOpen: false }),
}));
