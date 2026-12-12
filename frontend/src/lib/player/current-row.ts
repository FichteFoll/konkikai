type VerticalSpan = { top: number; bottom: number };

/**
 * Where the current row lies relative to the visible area of the playlist:
 * `"up"` or `"down"` when it is completely outside, `null` when any part of it shows.
 */
export function currentRowDirection(row: VerticalSpan, area: VerticalSpan): "up" | "down" | null {
  if (row.bottom <= area.top) return "up";
  if (row.top >= area.bottom) return "down";
  return null;
}
