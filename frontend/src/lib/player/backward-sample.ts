/** A status sample that lies well behind the local playing clock. */
export type BackwardSample = {
  playerId: string;
  /** Reported position in seconds. */
  position: number;
  /** Arrival time in ms since epoch. */
  receivedAt: number;
};

/** Seconds the server may deviate from the wall clock between two samples. */
const COHERENCE_TOLERANCE_S = 1.25;

/**
 * Whether `next` confirms the previously refused `previous`: the server
 * advanced by about the wall-clock time between both samples, so it really
 * plays behind the local clock, e.g. after a backward seek in the player
 * window. A late sample from a frozen tab is followed by up-to-date samples
 * and therefore confirms nothing, and samples queued during a freeze arrive
 * together while their positions are spread apart.
 */
export function confirmsBackwardSample(
  previous: BackwardSample | null,
  next: BackwardSample,
): boolean {
  if (!previous || previous.playerId !== next.playerId) return false;
  const serverAdvanceS = next.position - previous.position;
  const wallAdvanceS = (next.receivedAt - previous.receivedAt) / 1000;
  return Math.abs(serverAdvanceS - wallAdvanceS) < COHERENCE_TOLERANCE_S;
}
