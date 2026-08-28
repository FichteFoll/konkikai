import { create } from "zustand";
import { playerctlApi } from "./api";
import { clamp, parseMediaInput, isResolvableVideoUrl } from "./format";
import { PLAYERS, PREFERRED_PLAYERS, newItemId } from "./library";
import type {
  MediaItem,
  PlaybackStatus,
  PlayerId,
  SkipSeconds,
  ThemePreference,
} from "./types";

export interface PlayerRuntime {
  status: PlaybackStatus;
  position: number;
  volume: number;
  muted: boolean;
  /** Volume before mute, for unmute. */
  volumeBeforeMute: number;
  title: string;
  artist: string;
  duration: number;
  thumbnail?: string;
  startedAt: number | null;
  basePosition: number;
}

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
  /** Backend reachable; false after consecutive poll failures. */
  backendOnline: boolean;
  players: Record<string, PlayerRuntime>;

  selectPlayer: (id: string) => void;
  playPause: () => void;
  play: () => void;
  pause: () => void;
  previous: () => void;
  next: () => void;
  seekRelative: (delta: number) => void;
  seekAbsolute: (seconds: number) => void;
  setVolume: (value: number) => void;
  toggleMute: () => void;
  setPlaylistIndex: (index: number) => void;
  reorderPlaylist: (from: number, to: number) => void;
  /** Insert item immediately after the currently playing row (play next). */
  playNext: (id: string) => void;
  /** Move item to the end of the Syncplay playlist. */
  moveToEnd: (id: string) => void;
  addToPlaylist: (input: string) => MediaItem | null;
  removeFromPlaylist: (id: string) => void;
  /** Replace original playlist line (id) with a new raw string. */
  updatePlaylistItem: (id: string, nextRaw: string) => void;
  setSkipSeconds: (value: SkipSeconds) => void;
  setTheme: (theme: ThemePreference) => void;
  setKeepAwake: (value: boolean) => void;
  toggleRemaining: () => void;
  tick: () => void;
  setMediaSessionReady: (value: boolean) => void;
  setMediaSessionEnabled: (value: boolean) => void;
  refreshSelected: () => Promise<void>;
  refreshPlayers: () => Promise<void>;
  refreshPlaylist: () => Promise<void>;
}

function emptyRuntime(): PlayerRuntime {
  return {
    status: "Stopped",
    position: 0,
    volume: 0.7,
    muted: false,
    volumeBeforeMute: 0.7,
    title: "",
    artist: "",
    duration: 0,
    thumbnail: undefined,
    startedAt: null,
    basePosition: 0,
  };
}

function normalizeStatus(raw: string | null | undefined): PlaybackStatus {
  if (raw === "Playing" || raw === "Paused" || raw === "Stopped") return raw;
  return "Stopped";
}

function pathToMediaItem(path: string, _index?: number): MediaItem {
  const parsed = parseMediaInput(path);
  const audio = /\.(mp3|flac|m4a|aac|ogg|opus|wav)(\?|$)/i.test(parsed.source);
  return {
    // Stable id = original playlist line (filename or URL)
    id: path,
    title: parsed.title || path,
    artist: parsed.subtitle || "",
    duration: 0,
    source: path, // always the original unmangled line
    kind: audio ? "audio" : "video",
    year: parsed.year,
    subtitle: parsed.subtitle,
  };
}

/** Failed resolve attempts — do not retry until process reload. */
const failedTitleKeys = new Set<string>();
const inFlightTitleKeys = new Set<string>();
let titleResolveInFlight: Promise<void> | null = null;

function titleResolveKey(source: string) {
  return source.trim();
}

function isPlaceholderTitle(title: string) {
  return /^(YouTube|Vimeo|X|Reddit) video$/i.test(title);
}

/** Preserve yt-dlp titles across Syncplay playlist polls. */
function mergeResolvedTitles(
  next: MediaItem[],
  prev: MediaItem[],
): MediaItem[] {
  const prevTitle = new Map(prev.map((i) => [i.source, i.title]));
  return next.map((item) => {
    const was = prevTitle.get(item.source);
    if (was && !isPlaceholderTitle(was) && isPlaceholderTitle(item.title)) {
      return { ...item, title: was };
    }
    return item;
  });
}

/** Resolve allowlisted http(s) titles once via Flask → yt-dlp -J. */
async function resolvePlaylistTitles() {
  if (titleResolveInFlight) return titleResolveInFlight;

  titleResolveInFlight = (async () => {
    const items = usePlayerStore.getState().playlist;
    const pending = items.filter((item) => {
      if (!isResolvableVideoUrl(item.source)) return false;
      const key = titleResolveKey(item.source);
      if (failedTitleKeys.has(key) || inFlightTitleKeys.has(key)) return false;
      return isPlaceholderTitle(item.title);
    });

    for (const item of pending) {
      const key = titleResolveKey(item.source);
      inFlightTitleKeys.add(key);
      try {
        const res = await playerctlApi.resolveTitle(item.source);
        if (res.title) {
          usePlayerStore.setState((s) => ({
            playlist: s.playlist.map((row) =>
              titleResolveKey(row.source) === key
                ? { ...row, title: res.title! }
                : row,
            ),
          }));
        } else {
          failedTitleKeys.add(key);
        }
      } catch {
        failedTitleKeys.add(key);
      } finally {
        inFlightTitleKeys.delete(key);
      }
    }
  })().finally(() => {
    titleResolveInFlight = null;
  });

  return titleResolveInFlight;
}

function ensureRuntime(
  players: Record<string, PlayerRuntime>,
  id: string,
): Record<string, PlayerRuntime> {
  if (players[id]) return players;
  return { ...players, [id]: emptyRuntime() };
}

let pollInFlight = false;
let playlistInFlight = false;
let playersInFlight = false;
let pollFailures = 0;

export function getActiveTrack(args: {
  selectedPlayer: string;
  playlist: MediaItem[];
  currentIndex: number;
  players: Record<string, PlayerRuntime>;
}): MediaItem | null {
  const { selectedPlayer, playlist, currentIndex, players } = args;
  const runtime = players[selectedPlayer];
  // Always surface live metadata (incl. thumbnail) when the backend has any of it
  if (runtime && (runtime.title || runtime.artist || runtime.thumbnail)) {
    const fromPlaylist =
      playlist.length > 0
        ? playlist[clamp(currentIndex, 0, Math.max(0, playlist.length - 1))]
        : null;
    return {
      id: fromPlaylist?.id ?? `live-${selectedPlayer}`,
      title: runtime.title || fromPlaylist?.title || "Unknown Title",
      artist: runtime.artist || fromPlaylist?.artist || "Unknown Artist",
      duration: runtime.duration || fromPlaylist?.duration || 0,
      source: fromPlaylist?.source || runtime.title || selectedPlayer,
      kind: fromPlaylist?.kind ?? (selectedPlayer.startsWith("spotify") ? "audio" : "video"),
      year: fromPlaylist?.year,
      thumbnail: runtime.thumbnail || fromPlaylist?.thumbnail,
    };
  }
  if (selectedPlayer === "mpv" || selectedPlayer.startsWith("mpv")) {
    if (playlist.length === 0) return null;
    const idx = clamp(currentIndex, 0, playlist.length - 1);
    const item = playlist[idx] ?? null;
    if (!item) return null;
    if (runtime?.thumbnail) return { ...item, thumbnail: runtime.thumbnail };
    return item;
  }
  return null;
}

export function getDisplayPosition(
  state: Pick<PlayerStoreState, "players" | "selectedPlayer">,
  now = Date.now(),
): number {
  const runtime = state.players[state.selectedPlayer];
  if (!runtime) return 0;
  if (runtime.status !== "Playing" || runtime.startedAt == null) {
    return runtime.position;
  }
  const elapsed = (now - runtime.startedAt) / 1000;
  const pos = runtime.basePosition + elapsed;
  if (runtime.duration > 0) return Math.min(runtime.duration, Math.max(0, pos));
  return Math.max(0, pos);
}

export const usePlayerStore = create<PlayerStoreState>((set, get) => ({
  selectedPlayer: "mpv",
  availablePlayers: PREFERRED_PLAYERS.slice(),
  playlist: [],
  playlistPaths: [],
  currentIndex: 0,
  skipSeconds: 10,
  theme: "dark",
  keepAwake: false,
  mediaSessionReady: false,
  mediaSessionEnabled: true,
  showRemaining: false,
  backendOnline: true,
  players: Object.fromEntries(
    PLAYERS.map((p) => [p.id, emptyRuntime()]),
  ) as Record<string, PlayerRuntime>,

  selectPlayer: (id) => {
    set((s) => {
      const players = ensureRuntime(s.players, id);
      const runtime = players[id]!;
      return {
        selectedPlayer: id,
        players: {
          ...players,
          [id]: {
            ...runtime,
            thumbnail: runtime.thumbnail ?? playerctlApi.pendingThumb(id),
          },
        },
      };
    });
    void get().refreshSelected();
  },

  playPause: () => {
    const id = get().selectedPlayer;
    void playerctlApi.playPause(id).then(() => get().refreshSelected());
  },

  play: () => {
    const id = get().selectedPlayer;
    void playerctlApi.play(id).then(() => get().refreshSelected());
  },

  pause: () => {
    const id = get().selectedPlayer;
    void playerctlApi.pause(id).then(() => get().refreshSelected());
  },

  previous: () => {
    const state = get();
    const id = state.selectedPlayer;
    if (id === "mpv" || id.startsWith("mpv")) {
      if (state.playlistPaths.length === 0) return;
      const nextIndex =
        state.currentIndex <= 0
          ? state.playlistPaths.length - 1
          : state.currentIndex - 1;
      void playerctlApi.setSyncplayIndex(nextIndex).then(() => {
        set({ currentIndex: nextIndex });
        void get().refreshSelected();
        void get().refreshPlaylist();
      });
      return;
    }
    void playerctlApi.previous(id).then(() => get().refreshSelected());
  },

  next: () => {
    const state = get();
    const id = state.selectedPlayer;
    if (id === "mpv" || id.startsWith("mpv")) {
      if (state.playlistPaths.length === 0) return;
      const nextIndex = (state.currentIndex + 1) % state.playlistPaths.length;
      void playerctlApi.setSyncplayIndex(nextIndex).then(() => {
        set({ currentIndex: nextIndex });
        void get().refreshSelected();
        void get().refreshPlaylist();
      });
      return;
    }
    void playerctlApi.next(id).then(() => get().refreshSelected());
  },

  seekRelative: (delta) => {
    const id = get().selectedPlayer;
    void playerctlApi.seek(id, Math.trunc(delta)).then(() => get().refreshSelected());
  },

  seekAbsolute: (seconds) => {
    const id = get().selectedPlayer;
    void playerctlApi
      .seekAbsolute(id, Math.max(0, Math.floor(seconds)))
      .then(() => get().refreshSelected());
  },

  setVolume: (value) => {
    const id = get().selectedPlayer;
    const level = clamp(value, 0, 1);
    set((s) => {
      const players = ensureRuntime(s.players, id);
      const runtime = players[id]!;
      return {
        players: {
          ...players,
          [id]: {
            ...runtime,
            volume: level,
            muted: level <= 0,
            volumeBeforeMute: level > 0 ? level : runtime.volumeBeforeMute,
          },
        },
      };
    });
    void playerctlApi.setVolume(id, level);
  },

  toggleMute: () => {
    const state = get();
    const id = state.selectedPlayer;
    const runtime = state.players[id] ?? emptyRuntime();
    if (runtime.muted || runtime.volume <= 0) {
      const restore = runtime.volumeBeforeMute > 0 ? runtime.volumeBeforeMute : 0.7;
      get().setVolume(restore);
    } else {
      set((s) => {
        const players = ensureRuntime(s.players, id);
        const r = players[id]!;
        return {
          players: {
            ...players,
            [id]: { ...r, muted: true, volumeBeforeMute: r.volume },
          },
        };
      });
      void playerctlApi.setVolume(id, 0);
    }
  },

  setPlaylistIndex: (index) => {
    const state = get();
    if (state.playlistPaths.length === 0) return;
    const nextIndex = clamp(index, 0, state.playlistPaths.length - 1);
    set({ currentIndex: nextIndex, selectedPlayer: "mpv" });
    void playerctlApi.setSyncplayIndex(nextIndex).then(() => {
      void get().refreshSelected();
      void get().refreshPlaylist();
    });
  },

  reorderPlaylist: (from, to) => {
    const state = get();
    if (
      from === to ||
      from < 0 ||
      to < 0 ||
      from >= state.playlistPaths.length ||
      to >= state.playlistPaths.length
    ) {
      return;
    }
    const paths = [...state.playlistPaths];
    const [moved] = paths.splice(from, 1);
    paths.splice(to, 0, moved!);
    let currentIndex = state.currentIndex;
    if (currentIndex === from) currentIndex = to;
    else if (from < currentIndex && to >= currentIndex) currentIndex -= 1;
    else if (from > currentIndex && to <= currentIndex) currentIndex += 1;
    const playlist = paths.map((p, i) => pathToMediaItem(p, i));
    set({ playlistPaths: paths, playlist, currentIndex });
    void playerctlApi.setSyncplayPlaylist(paths);
  },

  playNext: (id) => {
    const state = get();
    const from = state.playlist.findIndex((item) => item.id === id);
    if (from < 0 || from === state.currentIndex) return;
    // Place immediately after the playing row (account for index shift when from < current)
    const to = from < state.currentIndex ? state.currentIndex : state.currentIndex + 1;
    if (from === to) return;
    get().reorderPlaylist(from, to);
  },

  moveToEnd: (id) => {
    const state = get();
    const from = state.playlist.findIndex((item) => item.id === id);
    if (from < 0) return;
    const to = state.playlistPaths.length - 1;
    if (from === to) return;
    get().reorderPlaylist(from, to);
  },

  addToPlaylist: (input) => {
    const trimmed = input.trim();
    if (!trimmed) return null;
    const paths = [...get().playlistPaths, trimmed];
    const playlist = paths.map((p, i) => pathToMediaItem(p, i));
    const item = playlist[playlist.length - 1]!;
    set({ playlistPaths: paths, playlist });
    void playerctlApi.setSyncplayPlaylist(paths);
    void resolvePlaylistTitles();
    return item;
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
    const paths = [...state.playlistPaths];
    paths[index] = trimmed;
    const playlist = paths.map((p, i) => pathToMediaItem(p, i));
    set({ playlistPaths: paths, playlist });
    void playerctlApi.setSyncplayPlaylist(paths);
    void resolvePlaylistTitles();
  },

  removeFromPlaylist: (id) => {
    const state = get();
    const index = state.playlist.findIndex((item) => item.id === id);
    if (index < 0) return;
    const paths = state.playlistPaths.filter((_, i) => i !== index);
    const playlist = paths.map((p, i) => pathToMediaItem(p, i));
    let currentIndex = state.currentIndex;
    if (paths.length === 0) currentIndex = 0;
    else if (index < currentIndex) currentIndex -= 1;
    else if (index === currentIndex) currentIndex = Math.min(currentIndex, paths.length - 1);
    set({ playlistPaths: paths, playlist, currentIndex });
    void playerctlApi.setSyncplayPlaylist(paths);
  },

  setSkipSeconds: (value) => set({ skipSeconds: value }),
  setTheme: (theme) => set({ theme }),
  setKeepAwake: (value) => set({ keepAwake: value }),
  toggleRemaining: () => set((s) => ({ showRemaining: !s.showRemaining })),
  setMediaSessionReady: (value) => set({ mediaSessionReady: value }),
  setMediaSessionEnabled: (value) => set({ mediaSessionEnabled: value, mediaSessionReady: value ? get().mediaSessionReady : false }),

  refreshPlayers: async () => {
    if (playersInFlight) return;
    playersInFlight = true;
    try {
      const list = await playerctlApi.players();
      const names = (Array.isArray(list) ? list : [])
        .map((n) => String(n).trim())
        .filter(Boolean);
      if (names.length === 0) return;
      set((s) => {
        let players = { ...s.players };
        for (const name of names) players = ensureRuntime(players, name);
        const selected = names.includes(s.selectedPlayer)
          ? s.selectedPlayer
          : names[0]!;
        return {
          availablePlayers: names,
          selectedPlayer: selected,
          players,
          backendOnline: true,
        };
      });
      pollFailures = 0;
    } catch {
      pollFailures += 1;
      if (pollFailures >= 3) set({ backendOnline: false });
    } finally {
      playersInFlight = false;
    }
  },

  refreshPlaylist: async () => {
    if (playlistInFlight) return;
    playlistInFlight = true;
    try {
      const [pl, cur] = await Promise.all([
        playerctlApi.syncplayPlaylist(),
        playerctlApi.syncplayCurrent(),
      ]);
      const paths = Array.isArray(pl.playlist) ? pl.playlist.map(String) : [];
      const prev = get().playlist;
      const playlist = mergeResolvedTitles(
        paths.map((p, i) => pathToMediaItem(p, i)),
        prev,
      );
      let currentIndex = 0;
      if (cur.current_item) {
        const idx = paths.findIndex((p) => p === cur.current_item);
        if (idx >= 0) currentIndex = idx;
      }
      set({ playlistPaths: paths, playlist, currentIndex, backendOnline: true });
      void resolvePlaylistTitles();
      pollFailures = 0;
    } catch {
      pollFailures += 1;
      if (pollFailures >= 3) set({ backendOnline: false });
    } finally {
      playlistInFlight = false;
    }
  },

  refreshSelected: async () => {
    if (pollInFlight) return;
    pollInFlight = true;
    const id = get().selectedPlayer;
    try {
      const [statusRes, meta, vol] = await Promise.all([
        playerctlApi.status(id).catch(() => ({ result: null as string | null })),
        playerctlApi.metadata(id).catch(() => null),
        playerctlApi.volume(id).catch(() => null),
      ]);
      const status = normalizeStatus(statusRes.result);
      const position = meta ? Number(meta.position) || 0 : get().players[id]?.position ?? 0;
      const duration = meta ? Number(meta.length) || 0 : get().players[id]?.duration ?? 0;
      const volume = vol && typeof vol.volume === "number" ? clamp(vol.volume, 0, 1) : get().players[id]?.volume ?? 0.7;

      set((s) => {
        const players = ensureRuntime(s.players, id);
        const prev = players[id]!;
        return {
          backendOnline: true,
          players: {
            ...players,
            [id]: {
              ...prev,
              status,
              position,
              basePosition: position,
              startedAt: status === "Playing" ? Date.now() : null,
              duration,
              volume,
              muted: volume <= 0 ? true : prev.muted && volume > 0 ? false : prev.muted,
              volumeBeforeMute: volume > 0 ? volume : prev.volumeBeforeMute,
              title: meta?.title ?? prev.title,
              artist: meta?.artist ?? prev.artist,
              // Prefer metadata URL; otherwise a pending URL that Flask will redirect
              // to the real hash (guarantees a /thumb/ request in the network tab).
              thumbnail:
                playerctlApi.thumbUrl(meta && "thumbnail" in meta ? meta.thumbnail : undefined) ??
                prev.thumbnail ??
                playerctlApi.pendingThumb(id),
            },
          },
        };
      });
      pollFailures = 0;
    } catch {
      pollFailures += 1;
      if (pollFailures >= 3) set({ backendOnline: false });
    } finally {
      pollInFlight = false;
    }
  },

  tick: () => {
    const state = get();
    // Smooth local advance between polls while Playing
    if (state.players[state.selectedPlayer]?.status === "Playing") {
      set((s) => {
        const id = s.selectedPlayer;
        const runtime = s.players[id];
        if (!runtime || runtime.status !== "Playing") return s;
        const position = getDisplayPosition(s);
        return {
          players: {
            ...s.players,
            [id]: { ...runtime, position },
          },
        };
      });
    }
  },
}));

/** Call once from the shell to start backend polling. */
export function startPlayerBackendSync() {
  const store = usePlayerStore.getState();
  // Seed a /thumb/_pending URL immediately so Cover mounts an <img> before the
  // first metadata poll completes (Flask redirects to the real hash).
  const id = store.selectedPlayer;
  usePlayerStore.setState((s) => {
    const players = ensureRuntime(s.players, id);
    const runtime = players[id]!;
    if (runtime.thumbnail) return s;
    return {
      players: {
        ...players,
        [id]: { ...runtime, thumbnail: playerctlApi.pendingThumb(id) },
      },
    };
  });
  void store.refreshPlayers();
  void store.refreshSelected();
  void store.refreshPlaylist();

  const statusTimer = window.setInterval(() => {
    void usePlayerStore.getState().refreshSelected();
  }, 1500);

  const playlistTimer = window.setInterval(() => {
    void usePlayerStore.getState().refreshPlaylist();
  }, 5000);

  const playersTimer = window.setInterval(() => {
    void usePlayerStore.getState().refreshPlayers();
  }, 10000);

  return () => {
    window.clearInterval(statusTimer);
    window.clearInterval(playlistTimer);
    window.clearInterval(playersTimer);
  };
}
