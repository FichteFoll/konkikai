import { create, type StoreApi } from "zustand";
import { konkikaiApi } from "./api";
import { streamHasTopic } from "./event-stream";
import { clamp } from "./format";
import { createLatestSender } from "./latest-sender";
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
import { loadPersistedSettings, persistSettings } from "./persisted-settings";
import { parseAnilistTitleLanguage, type AnilistTitleLanguage } from "./anilist-title-language";
import { chapterStepTarget, type Chapter } from "./chapters";
import {
  emptyRuntime,
  getDisplayPosition,
  patchPlayback,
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
  statusRequests,
} from "./server-samples";

import { parseSwipeAction, type SwipeActionId, type SwipeDirection } from "./swipe-actions";
import type { MediaItem, PlaybackStatus, SkipSeconds, ThemePreference } from "./types";

export interface PlayerStoreState {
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
  /** The backend announced its shutdown; cleared once it is online again. */
  backendStopped: boolean;
  /**
   * True only when the page was loaded via the loopback listener.
   * Set once from /api/capabilities; LAN clients never get true.
   */
  isLocal: boolean;
  /** mpv chapter markers for the current file (empty when unavailable). */
  chapters: Chapter[];
  /** Current mpv chapter index, or null if unknown / no chapters. */
  chapterIndex: number | null;
  /** mpv `path` the chapters list belongs to — drop markers when it changes. */
  chaptersPath: string | null;
  playback: PlayerRuntime;
  /** Playlist filter query; not persisted. */
  playlistFilter: string;
  /** Whether the playlist filter input is shown. */
  playlistFilterOpen: boolean;
  /** Incremented by `openPlaylistFilter` so the input focuses and selects its text. */
  playlistFilterFocusEpoch: number;
  /** Whether the playlist help sheet is shown. */
  playlistHelpOpen: boolean;

  playPause: () => void;
  play: () => void;
  pause: () => void;
  previous: () => void;
  next: () => void;
  /** Always previous playlist item (ignore chapters). */
  playlistPrevious: () => void;
  /** Always next playlist item (ignore chapters). */
  playlistNext: () => void;
  /** Previous mpv chapter; does nothing on the first one or without chapters. */
  chapterPrevious: () => void;
  /** Next mpv chapter; does nothing on the last one or without chapters. */
  chapterNext: () => void;
  /** Seek to the chapter with mpv chapter index `index`; does nothing when absent. */
  seekChapter: (index: number) => void;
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
  refreshChapters: () => Promise<void>;
  refreshStatus: () => Promise<void>;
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

/** Apply a block move and send it to Syncplay. */
function applyRowsMove(move: RowsMove | null): void {
  if (!move) return;
  usePlayerStore.setState(move.next);
  void konkikaiApi.applySyncplayPlaylistOps([
    { op: "move_paths", paths: move.paths, to: move.to },
  ]);
}

function refreshStatusAfterTrust(): void {
  window.setTimeout(() => void usePlayerStore.getState().refreshStatus(), LOCAL_TRUST_MS + 50);
}

/** Runtime patch that moves the playback clock to `position`, playing on if it was. */
function atPosition(position: number) {
  return (r: PlayerRuntime): Partial<PlayerRuntime> => ({
    position,
    basePosition: position,
    startedAt: r.status === "Playing" ? Date.now() : null,
  });
}

/** Optimistically show `status`, then send `command`. */
function sendPlaybackStatus(status: PlaybackStatus, command: () => Promise<unknown>): void {
  const position = getDisplayPosition(usePlayerStore.getState());
  grantLocalTrust();
  usePlayerStore.setState((s) =>
    patchPlayback(s.playback, () => ({
      status,
      position,
      basePosition: position,
      startedAt: status === "Playing" ? Date.now() : null,
    })),
  );
  void command().finally(refreshStatusAfterTrust);
}

/** One volume request in flight while the slider is dragged; the latest value follows. */
const pushVolume = createLatestSender(
  (level: number) => konkikaiApi.setVolume(level),
  (a, b) => a.toFixed(2) === b.toFixed(2),
);

/** Optimistically move playback to `position`, then send `command`. */
function sendSeek(position: number, command: () => Promise<unknown>): void {
  grantLocalTrust();
  usePlayerStore.setState((s) => patchPlayback(s.playback, atPosition(position)));
  void command().finally(refreshStatusAfterTrust);
}

function seekToChapter(target: Chapter): void {
  // Optimistic UI first so double-taps can chain without waiting for poll.
  const seq = ++chapterSeekSeq;
  grantLocalTrust(LOCAL_TRUST_MS + 500);
  usePlayerStore.setState((s) => ({
    chapterIndex: target.index,
    ...patchPlayback(s.playback, atPosition(target.time)),
  }));
  // Absolute chapter index (not delta) so concurrent taps do not race.
  void konkikaiApi.mpvSetChapter({ index: target.index }).then(
    (res) => {
      if (seq !== chapterSeekSeq) return;
      applyChapterPayload(usePlayerStore, res);
      refreshStatusAfterTrust();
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
    chapters: [],
    chapterIndex: null,
    chaptersPath: null,
  });
  void konkikaiApi.setSyncplayIndex(index).finally(() => {
    const state = usePlayerStore.getState();
    void state.refreshStatus();
    void state.refreshPlaylist();
    void state.refreshChapters();
  });
}

/** Previous or next playlist item (wrapping around). */
function stepPlaylist(delta: 1 | -1): void {
  const state = usePlayerStore.getState();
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
  const target = chapterStepTargetOf(usePlayerStore.getState(), delta);
  if (target) {
    seekToChapter(target);
    return;
  }
  stepPlaylist(delta);
}

/** Previous or next mpv chapter; nothing past the first or last one. */
function stepChapter(delta: 1 | -1): void {
  const target = chapterStepTargetOf(usePlayerStore.getState(), delta);
  if (target) seekToChapter(target);
}

function chapterStepTargetOf(state: PlayerStoreState, delta: 1 | -1): Chapter | null {
  return chapterStepTarget(state.chapters, state.chapterIndex, getDisplayPosition(state), delta);
}

export type PlayerStoreApi = StoreApi<PlayerStoreState>;

export const usePlayerStore = create<PlayerStoreState>((set, get) => ({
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
  backendStopped: false,
  isLocal: false,
  chapters: [],
  chapterIndex: null,
  chaptersPath: null,
  playback: emptyRuntime(),
  playlistFilter: "",
  playlistFilterOpen: false,
  playlistFilterFocusEpoch: 0,
  playlistHelpOpen: false,

  playPause: () => {
    const playing = get().playback.status === "Playing";
    sendPlaybackStatus(playing ? "Paused" : "Playing", konkikaiApi.playPause);
  },

  play: () => sendPlaybackStatus("Playing", konkikaiApi.play),

  pause: () => sendPlaybackStatus("Paused", konkikaiApi.pause),

  previous: () => stepTrack(-1),

  next: () => stepTrack(1),

  playlistPrevious: () => stepPlaylist(-1),

  playlistNext: () => stepPlaylist(1),

  chapterPrevious: () => stepChapter(-1),

  chapterNext: () => stepChapter(1),

  seekChapter: (index) => {
    const target = get().chapters.find((c) => c.index === index);
    if (target) seekToChapter(target);
  },

  seekRelative: (delta) => {
    const state = get();
    const dur = state.playback.duration;
    const target = getDisplayPosition(state) + delta;
    const position = dur > 0 ? clamp(target, 0, dur) : Math.max(0, target);
    sendSeek(position, () => konkikaiApi.seek(Math.trunc(delta)));
  },

  seekAbsolute: (seconds) => {
    const dur = get().playback.duration;
    const position = dur > 0 ? clamp(seconds, 0, dur) : Math.max(0, seconds);
    sendSeek(position, () => konkikaiApi.seekAbsolute(Math.max(0, Math.floor(position))));
  },

  setVolume: (value) => {
    const level = clamp(value, 0, 1);
    // Moving the slider of a muted player unmutes it, as in mpv's own OSC.
    const unmute = get().playback.muted && level > 0;
    grantVolumeTrust();
    set((s) => patchPlayback(s.playback, (r) => ({ volume: level, muted: r.muted && !unmute })));
    pushVolume(level);
    if (unmute) void konkikaiApi.setMute(false);
  },

  toggleMute: () => {
    const muted = !get().playback.muted;
    grantVolumeTrust();
    set((s) => patchPlayback(s.playback, () => ({ muted })));
    void konkikaiApi
      .setMute(muted)
      .catch(() => undefined)
      .finally(() => void get().refreshStatus());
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

  refreshChapters: async () => {
    try {
      const data = await konkikaiApi.mpvChapters();
      applyChapterListPayload(usePlayerStore, data);
    } catch {
      // Keep last good list on transient IPC blips — only clear when reported unavailable.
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
      });
    } catch {
      notePollFailure(usePlayerStore);
    } finally {
      playlistInFlight = false;
    }
  },

  refreshStatus: async () => {
    if (statusRequests.inFlight) {
      // Seek/play used to call refresh while a poll was in-flight → silent no-op
      // and multi-second visual lag until the next interval tick.
      statusRequests.pending = true;
      return;
    }
    statusRequests.inFlight = true;
    const seq = ++statusRequests.seq;
    try {
      const snap = await konkikaiApi.status();
      // Tab was backgrounded / a newer poll started — drop this sample.
      if (seq !== statusRequests.seq) {
        return;
      }
      applyStatusPayload(usePlayerStore, snap);
      // Keep chapter markers in lockstep with the playing file (title/path).
      if (!streamHasTopic("chapters")) {
        void get().refreshChapters();
      }
    } catch {
      notePollFailure(usePlayerStore);
    } finally {
      statusRequests.inFlight = false;
      if (statusRequests.pending) {
        statusRequests.pending = false;
        void get().refreshStatus();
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
