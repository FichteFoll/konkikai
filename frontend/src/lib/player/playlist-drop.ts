/**
 * Drop positions for a playlist drag while rows are hidden by the filter or
 * by collapsed groups. Positions are rest ranks: indices among the playlist
 * lines that are not being dragged, hidden ones included, as taken by
 * `reorderMany` and `moveWithSections`.
 */
import { sectionBlock, sectionEnds } from "./playlist-markers.ts";

/** A playlist line that is not being dragged, in playlist order. */
export type DropRow = {
  /** Rendered (not hidden by the filter or a collapsed group). */
  visible: boolean;
  /** Hidden because its group is collapsed; drops never land between such rows. */
  collapsed: boolean;
  /** The dragged block may land directly in front of this line. */
  canDropBefore: boolean;
};

/**
 * Rest rank for a drop in front of the visible row `below`
 * (`rows.length` for the end of the list), or null when no position
 * in the gap above it is allowed.
 * `origin` is the rest rank the first dragged line had before the drag.
 *
 * Between two visible rows, a block dragged down lands right after the
 * upper one and a block dragged up right before the lower one, so the
 * hidden rows in between move as little as possible.
 */
export function resolveDropRank(
  rows: readonly DropRow[],
  below: number,
  origin: number,
): number | null {
  let above = below - 1;
  while (above >= 0 && !rows[above]!.visible) above -= 1;
  // In front of a collapsed row is inside its group's hidden rows.
  const allowed = (rank: number) =>
    rank === rows.length || (!rows[rank]!.collapsed && rows[rank]!.canDropBefore);
  const candidates: number[] = [];
  for (let rank = above + 1; rank <= below; rank++) {
    if (allowed(rank)) candidates.push(rank);
  }
  if (candidates.length === 0) return null;
  if (above < origin && origin <= below && allowed(origin)) return origin;
  return origin <= above ? candidates[0]! : candidates[candidates.length - 1]!;
}

/**
 * Rest rank that appends to the section starting at line `start`:
 * in front of its end marker, or behind its last member without one.
 * `moving` holds the full-list indices of the dragged lines.
 */
export function sectionAppendRank(
  lines: readonly string[],
  start: number,
  moving: ReadonlySet<number>,
): number {
  const block = sectionBlock(lines, start);
  const ends = sectionEnds(lines);
  const end = block.find((index) => ends.get(index) === start);
  const target = end ?? Math.max(...block) + 1;
  let rank = 0;
  for (let index = 0; index < target; index++) {
    if (!moving.has(index)) rank += 1;
  }
  return rank;
}
