import { clamp } from "./format";
import type { MediaItem, PlaybackStatus } from "./types";

export interface PlayerRuntime {
  status: PlaybackStatus;
  position: number;
  volume: number;
  muted: boolean;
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

/** `playback` updated by `patch`, as a store update. */
export function patchPlayback(
  playback: PlayerRuntime,
  patch: (runtime: PlayerRuntime) => Partial<PlayerRuntime>,
): { playback: PlayerRuntime } {
  return { playback: { ...playback, ...patch(playback) } };
}

export function getDisplayPosition(state: { playback: PlayerRuntime }, now = Date.now()): number {
  const runtime = state.playback;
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
  playlist: MediaItem[];
  currentIndex: number;
  playback: PlayerRuntime;
}): MediaItem | null {
  const { playlist, currentIndex, playback: runtime } = args;
  // Always surface live metadata (incl. thumbnail) when the backend has any of it
  if (runtime.title || runtime.artist || runtime.thumbnail) {
    const fromPlaylist =
      playlist.length > 0
        ? playlist[clamp(currentIndex, 0, Math.max(0, playlist.length - 1))]
        : null;
    return {
      id: fromPlaylist?.id ?? "live-mpv",
      title: runtime.title || fromPlaylist?.title || "Unknown Title",
      artist: runtime.artist || fromPlaylist?.artist || "Unknown Artist",
      duration: runtime.duration || fromPlaylist?.duration || 0,
      source: fromPlaylist?.source || runtime.title || "mpv",
      kind: fromPlaylist?.kind ?? "video",
      year: fromPlaylist?.year,
      thumbnail: runtime.thumbnail || fromPlaylist?.thumbnail,
    };
  }
  if (playlist.length === 0) return null;
  const idx = clamp(currentIndex, 0, playlist.length - 1);
  const item = playlist[idx] ?? null;
  if (!item) return null;
  if (runtime.thumbnail) return { ...item, thumbnail: runtime.thumbnail };
  return item;
}
