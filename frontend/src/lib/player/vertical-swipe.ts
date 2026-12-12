/** Vertical travel below which a pointer gesture counts as a tap. */
export const SWIPE_MIN_PX = 12;
/** Vertical travel that counts as a swipe however slow it was. */
export const SWIPE_DISTANCE_PX = 48;
/** Speed in px/ms at which a shorter vertical move still counts as a flick. */
export const SWIPE_FLICK_PX_PER_MS = 0.5;

/** Classifies a pointer gesture by its travel (`dy` negative is up) and duration. */
export function verticalSwipe(dx: number, dy: number, durationMs: number): "up" | "down" | null {
  const distance = Math.abs(dy);
  if (distance < SWIPE_MIN_PX || distance <= Math.abs(dx)) return null;
  const fast = distance / Math.max(durationMs, 1) >= SWIPE_FLICK_PX_PER_MS;
  if (distance < SWIPE_DISTANCE_PX && !fast) return null;
  return dy < 0 ? "up" : "down";
}
