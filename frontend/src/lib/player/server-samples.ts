/**
 * Applying server samples from polls and the event stream to the store.
 */
import { playerctlApi, type PlayerStatus } from "./api";
import { currentChapterIndex, parseChapters } from "./chapters";
import { confirmsBackwardSample, type BackwardSample } from "./backward-sample";
import { streamHasTopic } from "./event-stream";
import { clamp } from "./format";
import { playlistIndexToShow, trustsLocalPlayback, trustsLocalVolume } from "./local-trust";
import { getDisplayPosition, ensureRuntime, isMpvPlayer, normalizeStatus } from "./player-runtime";
import { playlistFromPaths } from "./playlist-items";
import { enrichPlaylistTitles } from "./playlist-titles";
import type { PlayerStoreApi } from "./store";

/** Reject server samples this many seconds behind the local playing clock. */
const STALE_BACKWARD_S = 4;
/** Last sample rejected as stale; a confirming successor is applied after all. */
let refusedBackwardSample: BackwardSample | null = null;

/**
 * Status poll bookkeeping, shared with the backend sync.
 * `seq` is bumped on each status request and when a tab becomes visible again
 * so a late response from a frozen mobile tab cannot rewind the seek bar.
 */
export const statusRequests = { seq: 0, inFlight: false, pending: false };

let pollFailures = 0;

export function notePollSuccess(): void {
  pollFailures = 0;
}

/** Count a failed poll; the backend counts as offline after three in a row. */
export function notePollFailure(store: PlayerStoreApi): void {
  pollFailures += 1;
  if (pollFailures >= 3) store.setState({ backendOnline: false });
}

/** Apply a chapter list payload from /api/mpv/chapters or chapter seek. */
export function applyChapterPayload(
  store: PlayerStoreApi,
  data: {
    available?: boolean;
    path?: string | null;
    chapters?: { index?: number; time?: number; title?: string | null }[] | null;
    chapter?: number | null;
  },
): void {
  if (!data || data.available === false || !Array.isArray(data.chapters)) {
    store.setState({ chapters: [], chapterIndex: null, chaptersPath: null });
    return;
  }
  const path = typeof data.path === "string" && data.path ? data.path : null;
  const chapters = parseChapters(data.chapters);
  const chapterIndex = currentChapterIndex(
    data.chapter,
    chapters,
    getDisplayPosition(store.getState()),
  );
  store.setState({ chapters, chapterIndex, chaptersPath: path });
}

/** Apply an `/api/status` sample, from a poll or the event stream. */
export function applyStatusPayload(store: PlayerStoreApi, id: string, snap: PlayerStatus): void {
  const status = normalizeStatus(snap.result);
  const serverPosition = Number(snap.position) || 0;
  const duration = Number(snap.length) || 0;
  const nativeMute = typeof snap.muted === "boolean";
  const thumb = playerctlApi.thumbUrl(snap.thumbnail) ?? undefined;
  const trusting = trustsLocalPlayback();
  const trustingVolume = trustsLocalVolume();
  let durationChanged = false;

  store.setState((s) => {
    const players = ensureRuntime(s.players, id);
    const prev = players[id]!;
    const nextThumb = thumb ?? prev.thumbnail ?? playerctlApi.pendingThumb(id);
    const volume =
      !trustingVolume && typeof snap.volume === "number" ? clamp(snap.volume, 0, 1) : prev.volume;
    const muted = !trustingVolume && nativeMute ? snap.muted === true : prev.muted;
    const predicted =
      prev.status === "Playing" && prev.startedAt != null
        ? prev.basePosition + (Date.now() - prev.startedAt) / 1000
        : prev.position;

    // During local-trust window, keep optimistic position & status so the
    // bar / play button do not snap back to a stale server sample.
    const statusOut = trusting ? prev.status : status;
    const nextDuration = duration || prev.duration;
    durationChanged = Math.abs(prev.duration - nextDuration) >= 0.5;
    const posDrift = Math.abs(predicted - serverPosition);
    // Local free-run past the reported end (or short/wrong duration metadata)
    // clamps the seek bar to 100%. Once that happens, server is always
    // "behind" predicted and STALE_BACKWARD would refuse every resync.
    const pastReportedEnd = nextDuration > 0 && predicted >= nextDuration - 0.05;
    // Mobile Firefox often delivers a status sample that started before the
    // tab was frozen; applying it rewinds the bar by minutes. Keep the local
    // playing clock when the server is clearly behind, unless a successive
    // sample confirms it (a backward seek in the player window), and not when
    // we have already hit the duration clamp (see pastReportedEnd above).
    const backwardSample: BackwardSample = {
      playerId: id,
      position: serverPosition,
      receivedAt: Date.now(),
    };
    // Local clock while playing; otherwise the last applied position. A long
    // mobile dormancy (or host restart mid-freeze) often delivers a single
    // paused/stopped sample at 0:00 — refuse that unless a later sample confirms.
    const localPos =
      statusOut === "Playing" && prev.startedAt != null ? predicted : prev.position;
    const refuseBackward =
      !trusting &&
      !pastReportedEnd &&
      localPos > STALE_BACKWARD_S &&
      serverPosition + STALE_BACKWARD_S < localPos &&
      !confirmsBackwardSample(refusedBackwardSample, backwardSample);
    refusedBackwardSample = refuseBackward ? backwardSample : null;

    // Metadata-only changes must not reset the playback clock (that was
    // invalidating seek-bar deps and causing visible jumps every poll).
    const playbackSteady =
      prev.status === statusOut &&
      (statusOut !== "Playing" ||
        (prev.startedAt != null && (trusting || posDrift < 1.25) && !pastReportedEnd));

    let position: number;
    let basePosition: number;
    let startedAt: number | null;
    if (trusting) {
      position = predicted;
      basePosition = prev.basePosition;
      startedAt =
        statusOut === "Playing"
          ? (prev.startedAt ??
            Date.now() - Math.max(0, predicted - (prev.basePosition || 0)) * 1000)
          : null;
    } else if (
      // Must re-anchor once we hit the duration ceiling while still playing,
      // otherwise the bar stays at 100% forever.
      statusOut === "Playing" &&
      pastReportedEnd &&
      serverPosition + 0.5 < nextDuration
    ) {
      position = serverPosition;
      basePosition = serverPosition;
      startedAt = Date.now();
    } else if (playbackSteady && statusOut === "Playing" && prev.startedAt != null) {
      // Re-anchor every ~20s so a free-running local clock cannot drift
      // forever or appear frozen after long desktop sessions.
      const anchorAgeS = (Date.now() - prev.startedAt) / 1000;
      if (anchorAgeS >= 20 && posDrift >= 0.35 && posDrift < STALE_BACKWARD_S) {
        position = serverPosition;
        basePosition = serverPosition;
        startedAt = Date.now();
      } else {
        position = predicted;
        basePosition = prev.basePosition;
        startedAt = prev.startedAt;
      }
    } else if (refuseBackward) {
      position = predicted;
      basePosition = prev.basePosition;
      startedAt = prev.startedAt;
    } else if (statusOut === "Playing") {
      position = serverPosition;
      basePosition = serverPosition;
      startedAt = Date.now();
    } else {
      position = serverPosition;
      basePosition = serverPosition;
      startedAt = null;
    }

    const nextTitle = snap.title ?? prev.title;
    const nextArtist = snap.artist ?? prev.artist;
    const same =
      prev.status === statusOut &&
      posDrift < 1.25 &&
      Math.abs(prev.duration - nextDuration) < 0.5 &&
      Math.abs(prev.volume - volume) < 0.01 &&
      prev.nativeMute === nativeMute &&
      prev.muted === muted &&
      prev.thumbnail === nextThumb &&
      prev.title === nextTitle &&
      prev.artist === nextArtist &&
      prev.startedAt === startedAt &&
      prev.basePosition === basePosition;
    if (same) {
      return s.backendOnline ? s : { ...s, backendOnline: true };
    }
    return {
      backendOnline: true,
      players: {
        ...players,
        [id]: {
          ...prev,
          status: statusOut,
          position,
          basePosition,
          startedAt,
          duration: nextDuration,
          volume,
          muted,
          nativeMute,
          title: nextTitle,
          artist: nextArtist,
          thumbnail: nextThumb,
        },
      },
    };
  });
  notePollSuccess();
  // Streamed chapters are not refetched after every status sample, so a list
  // applied before the new file's duration arrived may have been cut short.
  if (durationChanged && isMpvPlayer(id) && streamHasTopic("chapters")) {
    void store.getState().refreshChapters();
  }
}

export type PlaylistPayload = {
  playlist?: unknown[];
  current_item?: string | null;
  autoplay?: boolean;
};

/** Apply the Syncplay playlist and current item, from a poll or the event stream. */
export function applyPlaylistPayload(store: PlayerStoreApi, data: PlaylistPayload): void {
  const paths = Array.isArray(data.playlist) ? data.playlist.map(String) : [];
  let serverIndex = 0;
  if (data.current_item) {
    const idx = paths.findIndex((p) => p === data.current_item);
    if (idx >= 0) serverIndex = idx;
  }

  const currentIndex = playlistIndexToShow(serverIndex, paths.length);

  const prev = store.getState();
  const pathsEqual =
    prev.playlistPaths.length === paths.length &&
    prev.playlistPaths.every((p, i) => p === paths[i]);
  // Shared server setting — always pick up from playlist poll when present.
  const autoplayUpdate =
    typeof data.autoplay === "boolean" && data.autoplay !== prev.autoplay
      ? { autoplay: data.autoplay }
      : {};

  if (pathsEqual) {
    // Index-only or no-op polls must not rebuild MediaItems.
    if (prev.currentIndex !== currentIndex) {
      store.setState({ currentIndex, backendOnline: true, ...autoplayUpdate });
    } else if (!prev.backendOnline || Object.keys(autoplayUpdate).length) {
      store.setState({ backendOnline: true, ...autoplayUpdate });
    }
  } else {
    const playlist = playlistFromPaths(paths, prev.playlist);
    store.setState({
      playlistPaths: paths,
      playlist,
      currentIndex,
      backendOnline: true,
      ...autoplayUpdate,
    });
    enrichPlaylistTitles(store);
  }
  notePollSuccess();
}

export type MpvChaptersPayload = Awaited<ReturnType<typeof playerctlApi.mpvChapters>>;

/** Apply an `/api/mpv/chapters` list, from a poll or the event stream. */
export function applyChapterListPayload(
  store: PlayerStoreApi,
  id: string,
  data: MpvChaptersPayload,
): void {
  if (!data.available || !Array.isArray(data.chapters)) {
    store.setState({ chapters: [], chapterIndex: null, chaptersPath: null });
    return;
  }
  const path = typeof data.path === "string" && data.path ? data.path : null;
  const prev = store.getState();
  // New file path → never keep previous episode markers.
  if (path && prev.chaptersPath && path !== prev.chaptersPath) {
    store.setState({ chapters: [], chapterIndex: null, chaptersPath: path });
  }
  const chapters = parseChapters(data.chapters);
  // Only drop out-of-range markers when duration is trustworthy and chapters
  // would clearly belong to a longer/other file (avoid wiping during load).
  const dur = prev.players[id]?.duration ?? 0;
  const maxT = chapters.reduce((m, c) => Math.max(m, c.time), 0);
  const filtered =
    dur > 30 && maxT > dur + 5 ? chapters.filter((c) => c.time <= dur + 1.0) : chapters;
  const chapterIndex = currentChapterIndex(data.chapter, filtered, getDisplayPosition(prev));
  const same =
    prev.chaptersPath === path &&
    prev.chapterIndex === chapterIndex &&
    prev.chapters.length === filtered.length &&
    prev.chapters.every((c, i) => c.time === filtered[i]!.time && c.index === filtered[i]!.index);
  if (!same) store.setState({ chapters: filtered, chapterIndex, chaptersPath: path });
}
