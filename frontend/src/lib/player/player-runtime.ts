import { clamp } from "./format";
import type { MediaItem, PlaybackStatus } from "./types";

export interface PlayerRuntime {
  status: PlaybackStatus;
  position: number;
  volume: number;
  muted: boolean;
  /** The player reports and sets mute itself; otherwise mute is emulated with volume 0. */
  nativeMute: boolean;
  /** Volume before an emulated mute, for unmute. */
  volumeBeforeMute: number;
  title: string;
  artist: string;
  duration: number;
  thumbnail?: string;
  startedAt: number | null;
  basePosition: number;
}

export function emptyRuntime(): PlayerRuntime {
  return {
    status: "Stopped",
    position: 0,
    volume: 0.7,
    muted: false,
    nativeMute: false,
    volumeBeforeMute: 0.7,
    title: "",
    artist: "",
    duration: 0,
    thumbnail: undefined,
    startedAt: null,
    basePosition: 0,
  };
}

export function normalizeStatus(raw: string | null | undefined): PlaybackStatus {
  if (raw === "Playing" || raw === "Paused" || raw === "Stopped") return raw;
  return "Stopped";
}

export function ensureRuntime(
  players: Record<string, PlayerRuntime>,
  id: string,
): Record<string, PlayerRuntime> {
  if (players[id]) return players;
  return { ...players, [id]: emptyRuntime() };
}

/** `players` with the runtime of `id` updated by `patch`, as a store update. */
export function patchRuntime(
  players: Record<string, PlayerRuntime>,
  id: string,
  patch: (runtime: PlayerRuntime) => Partial<PlayerRuntime>,
): { players: Record<string, PlayerRuntime> } {
  const ensured = ensureRuntime(players, id);
  const runtime = ensured[id]!;
  return { players: { ...ensured, [id]: { ...runtime, ...patch(runtime) } } };
}

export function isMpvPlayer(id: string): boolean {
  return id === "mpv" || id.startsWith("mpv");
}

export function getDisplayPosition(
  state: { players: Record<string, PlayerRuntime>; selectedPlayer: string },
  now = Date.now(),
): number {
  const runtime = state.players[state.selectedPlayer];
  if (!runtime) return 0;
  if (runtime.status !== "Playing") {
    return runtime.position;
  }
  // Playing without a clock base — fall back to last known position (poll should
  // re-anchor on the next status). Avoid appearing frozen at 0 after long runs.
  if (runtime.startedAt == null) {
    return runtime.position || runtime.basePosition || 0;
  }
  const elapsed = (now - runtime.startedAt) / 1000;
  const pos = runtime.basePosition + elapsed;
  if (runtime.duration > 0) return Math.min(runtime.duration, Math.max(0, pos));
  return Math.max(0, pos);
}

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
  if (isMpvPlayer(selectedPlayer)) {
    if (playlist.length === 0) return null;
    const idx = clamp(currentIndex, 0, playlist.length - 1);
    const item = playlist[idx] ?? null;
    if (!item) return null;
    if (runtime?.thumbnail) return { ...item, thumbnail: runtime.thumbnail };
    return item;
  }
  return null;
}
