/** A status sample that lies well behind the local playing clock. */
export type BackwardSample = {
  /** Reported position in seconds. */
  position: number;
  /** Arrival time in ms since epoch. */
  receivedAt: number;
  /** Whether the server reported playback as running. */
  playing: boolean;
};

/** Seconds the server may deviate from the wall clock between two samples. */
const COHERENCE_TOLERANCE_S = 1.25;

/**
 * Whether `next` confirms the previously refused `previous`: the server
 * advanced by about the wall-clock time between both samples while playing,
 * or stayed put while paused, so it really is behind the local clock,
 * e.g. after a backward seek in the player window. A late sample from a frozen tab is followed by up-to-date samples
 * and therefore confirms nothing, and samples queued during a freeze arrive
 * together while their positions are spread apart.
 */
export function confirmsBackwardSample(
  previous: BackwardSample | null,
  next: BackwardSample,
): boolean {
  if (!previous || previous.playing !== next.playing) return false;
  const serverAdvanceS = next.position - previous.position;
  const expectedAdvanceS = next.playing ? (next.receivedAt - previous.receivedAt) / 1000 : 0;
  return Math.abs(serverAdvanceS - expectedAdvanceS) < COHERENCE_TOLERANCE_S;
}
