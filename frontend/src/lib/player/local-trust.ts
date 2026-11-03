/**
 * Windows after a local change during which server samples must not undo
 * the optimistic state, because the server may not have applied it yet.
 */
import { clamp } from "./format";

export const LOCAL_TRUST_MS = 1000;

/** Ignore server position/status until this time (ms since epoch) after local seeks/play. */
let localTrustUntil = 0;

export function grantLocalTrust(ms = LOCAL_TRUST_MS): void {
  localTrustUntil = Date.now() + ms;
}

export function trustsLocalPlayback(): boolean {
  return Date.now() < localTrustUntil;
}

/**
 * Ignore sampled volume and mute until this time (ms since epoch) after a
 * local change, kept apart from `localTrustUntil` so that moving the volume
 * slider does not also freeze the seek bar.
 */
let volumeTrustUntil = 0;

export function grantVolumeTrust(): void {
  volumeTrustUntil = Date.now() + LOCAL_TRUST_MS;
}

export function trustsLocalVolume(): boolean {
  return Date.now() < volumeTrustUntil;
}

/**
 * Ignore server playlist current_item until confirmed or this deadline.
 * Syncplay index changes can lag well past the 3s status poll / 12s playlist poll.
 */
let playlistIndexTrustUntil = 0;
/** Index we optimistically selected; clear trust early when server matches. */
let playlistIndexTrusted: number | null = null;
/** Max hold even if server never confirms (ms). */
const PLAYLIST_INDEX_TRUST_MS = 20_000;

export function grantPlaylistIndexTrust(index: number, ms = PLAYLIST_INDEX_TRUST_MS): void {
  playlistIndexTrusted = index;
  playlistIndexTrustUntil = Date.now() + ms;
}

/**
 * Current index to show for the server's `serverIndex` in a playlist of
 * `length` rows: the optimistic one while it is held, which ends once the
 * server confirms it or the hold expires.
 */
export function playlistIndexToShow(serverIndex: number, length: number): number {
  if (playlistIndexTrusted == null) return serverIndex;
  if (serverIndex === playlistIndexTrusted || Date.now() >= playlistIndexTrustUntil) {
    playlistIndexTrusted = null;
    playlistIndexTrustUntil = 0;
    return serverIndex;
  }
  return clamp(playlistIndexTrusted, 0, Math.max(0, length - 1));
}
