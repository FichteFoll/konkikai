import { mediaBasename } from "./format.ts";
import { parsePlaylistMarker, playlistSections, sectionEnds } from "./playlist-markers.ts";
import type { MediaItem } from "./types.ts";

/** Why a row is not rendered; null when it is visible. */
export type RowHiddenBy = "filter" | "collapse" | null;

export type PlaylistView = {
  /** Per playlist index. */
  hiddenBy: RowHiddenBy[];
  /** Section start index -> counter shown on its header. */
  sectionSizes: Map<number, number>;
};

export function matchesPlaylistFilter(item: MediaItem, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  const displayed = `${item.title} ${item.episodeLabel ?? ""}`.toLowerCase();
  return displayed.includes(q) || mediaBasename(item.source).toLowerCase().includes(q);
}

export function playlistView(
  items: readonly MediaItem[],
  opts: { query: string; collapsed: ReadonlySet<string>; currentId: string | null },
): PlaylistView {
  const lines = items.map((item) => item.source);
  const sections = playlistSections(lines);
  const ends = sectionEnds(lines);
  const isCollapsed = (start: number | null | undefined) =>
    start != null && opts.collapsed.has(lines[start]);

  const sectionSizes = new Map<number, number>();
  lines.forEach((line, index) => {
    if (parsePlaylistMarker(line)?.kind === "section") sectionSizes.set(index, 0);
  });

  const hiddenBy = items.map((item, index): RowHiddenBy => {
    if (parsePlaylistMarker(item.source)) return isCollapsed(ends.get(index)) ? "collapse" : null;
    const start = sections[index];
    const matches = matchesPlaylistFilter(item, opts.query);
    if (matches && start != null) sectionSizes.set(start, (sectionSizes.get(start) ?? 0) + 1);
    if (item.id === opts.currentId) return null;
    if (isCollapsed(start)) return "collapse";
    return matches ? null : "filter";
  });

  return { hiddenBy, sectionSizes };
}

/** Non-marker rows: how many match `query`, and how many there are. */
export function playlistFilterCounts(
  items: readonly MediaItem[],
  query: string,
): { matches: number; total: number } {
  const rows = items.filter((item) => !parsePlaylistMarker(item.source));
  return {
    matches: rows.filter((item) => matchesPlaylistFilter(item, query)).length,
    total: rows.length,
  };
}

/** Ids from `fromId` to `toId` inclusive, in playlist order, visible rows only. */
export function rangeIds(
  items: readonly MediaItem[],
  hiddenBy: readonly RowHiddenBy[],
  fromId: string,
  toId: string,
): string[] {
  const from = items.findIndex((item) => item.id === fromId);
  const to = items.findIndex((item) => item.id === toId);
  if (from < 0 || to < 0) return to < 0 ? [] : [toId];
  const lo = Math.min(from, to);
  const hi = Math.max(from, to);
  return items
    .slice(lo, hi + 1)
    .filter((_, offset) => hiddenBy[lo + offset] === null)
    .map((item) => item.id);
}

/** `selected` without the ids of hidden rows or rows no longer in `items`. */
export function visibleSelection(
  items: readonly MediaItem[],
  hiddenBy: readonly RowHiddenBy[],
  selected: ReadonlySet<string>,
): Set<string> {
  const visible = new Set<string>();
  items.forEach((item, index) => {
    if (hiddenBy[index] === null && selected.has(item.id)) visible.add(item.id);
  });
  return visible;
}
