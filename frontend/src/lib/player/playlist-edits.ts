/**
 * Playlist edits as pure functions of the store's playlist fields.
 * Each returns the next fields, or null when nothing changes; the store
 * applies them optimistically and sends the matching Syncplay write.
 */
import { clamp, isNetworkMediaPath, mediaBasename } from "./format.ts";
import {
  isPlaylistSeparator,
  isQueueAction,
  parsePlaylistMarker,
  renameSectionMarker,
  sanitizeSectionName,
  sectionEnds,
} from "./playlist-markers.ts";
import { pathToMediaItem, rowsForPaths } from "./playlist-items.ts";
import type { MediaItem } from "./types.ts";

export type PlaylistState = {
  /** Raw Syncplay paths (same order as playlist). */
  playlistPaths: string[];
  playlist: MediaItem[];
  currentIndex: number;
};

type Row = { path: string; item: MediaItem };

/** Rows moved by `moveRows`, and where they went in the remaining rows. */
export type RowsMove = { next: PlaylistState; paths: string[]; to: number };

/** Outcome of adding a path: inserted, an existing row moved there instead, or nothing changed. */
export type PathAdd = "added" | "moved" | null;

/** A removed path and its index in the playlist it was removed from. */
export type RemovedRow = { index: number; path: string };

/** Where the next episode of row `rowIndex` goes: below it, or at the end once it has been played. */
export function nextEpisodeInsertIndex(rowIndex: number, played: boolean, length: number): number {
  return played ? length : rowIndex + 1;
}

/** Whether the next episode of row `rowIndex` goes to the end of the list. */
export function nextEpisodeGoesToEnd(rowIndex: number, played: boolean, length: number): boolean {
  return nextEpisodeInsertIndex(rowIndex, played, length) === length;
}

function currentId(state: PlaylistState): string | undefined {
  return state.playlist[state.currentIndex]?.id;
}

/** Playlist made of `rows`, still pointing at the row with id `playingId`. */
function fromRows(rows: Row[], playingId: string | undefined): PlaylistState {
  const playlist = rows.map((row) => row.item);
  return {
    playlistPaths: rows.map((row) => row.path),
    playlist,
    currentIndex: Math.max(
      0,
      playlist.findIndex((item) => item.id === playingId),
    ),
  };
}

/** Move a single row, keeping the current index on the playing row. */
export function moveRow(state: PlaylistState, from: number, to: number): PlaylistState | null {
  const length = state.playlistPaths.length;
  if (from === to || from < 0 || to < 0 || from >= length || to >= length) return null;
  const paths = [...state.playlistPaths];
  const items = [...state.playlist];
  const [movedPath] = paths.splice(from, 1);
  const [movedItem] = items.splice(from, 1);
  if (movedPath == null || movedItem == null) return null;
  paths.splice(to, 0, movedPath);
  items.splice(to, 0, movedItem);
  let currentIndex = state.currentIndex;
  if (currentIndex === from) currentIndex = to;
  else if (from < currentIndex && to >= currentIndex) currentIndex -= 1;
  else if (from > currentIndex && to <= currentIndex) currentIndex += 1;
  // Keep existing MediaItem objects (aniparse titles, episode labels, …)
  return { playlistPaths: paths, playlist: items, currentIndex };
}

/**
 * Move the rows in `ids` as one block, preserving their order, to the index
 * that `insertAt` picks among the remaining rows.
 */
function moveRows(
  state: PlaylistState,
  ids: ReadonlySet<string>,
  insertAt: (rest: Row[]) => number,
): RowsMove | null {
  const moving: Row[] = [];
  const rest: Row[] = [];
  state.playlist.forEach((item, i) => {
    (ids.has(item.id) ? moving : rest).push({ path: state.playlistPaths[i]!, item });
  });
  if (moving.length === 0) return null;
  const to = insertAt(rest);
  const merged = [...rest.slice(0, to), ...moving, ...rest.slice(to)];
  if (merged.every((row, i) => row.item.id === state.playlist[i]?.id)) return null;
  return {
    next: fromRows(merged, currentId(state)),
    paths: moving.map((row) => row.path),
    to,
  };
}

/**
 * Play next / queue: insert right after the playing row, or, when some row
 * lies outside of the playing row's region between marker lines, at the end
 * of that region. The playing row itself stays where it is.
 */
export function playRowsNext(state: PlaylistState, ids: string[]): RowsMove | null {
  const playingId = currentId(state);
  const moving = new Set(ids);
  if (playingId != null) moving.delete(playingId);
  const indices = state.playlist.flatMap((item, i) => (moving.has(item.id) ? [i] : []));
  const queue = isQueueAction(indices, state.playlistPaths, state.currentIndex);
  return moveRows(state, moving, (rest) => {
    const after = rest.findIndex((row) => row.item.id === playingId) + 1;
    if (!queue) return after;
    const marker = rest.findIndex((row, i) => i >= after && isPlaylistSeparator(row.path));
    return marker >= 0 ? marker : rest.length;
  });
}

/** Move rows to the end of the playlist. */
export function moveRowsToEnd(state: PlaylistState, ids: string[]): RowsMove | null {
  return moveRows(state, new Set(ids), (rest) => rest.length);
}

/** Move rows as one block, `to` counted in the list without them. */
export function moveRowsTo(state: PlaylistState, ids: string[], to: number): RowsMove | null {
  return moveRows(state, new Set(ids), (rest) => clamp(to, 0, rest.length));
}

/** Indices of the rows in `ids`. */
export function rowIndices(state: PlaylistState, ids: string[]): Set<number> {
  const idSet = new Set(ids);
  const indices = new Set<number>();
  state.playlist.forEach((item, index) => {
    if (idSet.has(item.id)) indices.add(index);
  });
  return indices;
}

/** Playlist in `order`: original indices, and new marker lines. */
export function reorderRows(state: PlaylistState, order: (number | string)[]): PlaylistState {
  const rows = order.map((entry) =>
    typeof entry === "number"
      ? { path: state.playlistPaths[entry]!, item: state.playlist[entry]! }
      : { path: entry, item: pathToMediaItem(entry) },
  );
  return fromRows(rows, currentId(state));
}

/**
 * Remove the rows in `ids`, with the closing marker of every removed section.
 * The current index stays on the playing row, or on the row that took its place.
 * `rows` lists the removed paths with their former indices, in ascending order.
 */
export function removeRows(
  state: PlaylistState,
  ids: string[],
): { next: PlaylistState; removed: string[]; rows: RemovedRow[] } | null {
  const idSet = new Set(ids);
  for (const [end, start] of sectionEnds(state.playlistPaths)) {
    if (idSet.has(state.playlist[start]!.id)) idSet.add(state.playlist[end]!.id);
  }
  const keptPaths: string[] = [];
  const keptItems: MediaItem[] = [];
  const rows: RemovedRow[] = [];
  let removedBeforeCurrent = 0;
  state.playlist.forEach((item, i) => {
    const path = state.playlistPaths[i]!;
    if (idSet.has(item.id)) {
      if (i < state.currentIndex) removedBeforeCurrent += 1;
      rows.push({ index: i, path });
      return;
    }
    keptPaths.push(path);
    keptItems.push(item);
  });
  if (rows.length === 0) return null;
  const currentIndex =
    keptPaths.length === 0
      ? 0
      : clamp(state.currentIndex - removedBeforeCurrent, 0, keptPaths.length - 1);
  return {
    next: { playlistPaths: keptPaths, playlist: keptItems, currentIndex },
    removed: rows.map((row) => row.path),
    rows,
  };
}

/**
 * Undo of `removeRows`: insert `rows` at their former indices, in ascending
 * order and clamped to the playlist, skipping paths that are listed again.
 * `inserted` holds each inserted path with the index it was inserted at.
 * The current index stays on the playing row.
 */
export function restoreRows(
  state: PlaylistState,
  rows: RemovedRow[],
): { next: PlaylistState; inserted: RemovedRow[] } | null {
  const paths = [...state.playlistPaths];
  const inserted: RemovedRow[] = [];
  for (const row of [...rows].sort((a, b) => a.index - b.index)) {
    if (isDuplicatePath(paths, row.path)) continue;
    const index = clamp(row.index, 0, paths.length);
    paths.splice(index, 0, row.path);
    inserted.push({ index, path: row.path });
  }
  if (inserted.length === 0) return null;
  const playlist = rowsForPaths(paths, state.playlist);
  const restored = paths.map((path, i) => ({ path, item: playlist[i]! }));
  return { next: fromRows(restored, currentId(state)), inserted };
}

/**
 * Index of the row that already holds `input`, or -1. URLs only match exactly,
 * since e.g. all YouTube URLs share the basename "watch"; local files also
 * match by basename.
 */
export function listedPathIndex(paths: string[], input: string): number {
  const incomingIsUrl = isNetworkMediaPath(input);
  const base = mediaBasename(input) || input;
  return paths.findIndex((p) => {
    if (p === input) return true;
    if (incomingIsUrl) return false;
    if (isNetworkMediaPath(p)) return false;
    return (mediaBasename(p) || p) === base;
  });
}

function isDuplicatePath(paths: string[], input: string): boolean {
  return listedPathIndex(paths, input) >= 0;
}

/** Insert `input` at `index` (clamped), unless it is blank or already listed. */
export function insertPath(
  state: PlaylistState,
  index: number,
  input: string,
): { next: PlaylistState; path: string; item: MediaItem } | null {
  const path = input.trim();
  if (!path || isDuplicatePath(state.playlistPaths, path)) return null;
  const at = clamp(index, 0, state.playlistPaths.length);
  const paths = [...state.playlistPaths.slice(0, at), path, ...state.playlistPaths.slice(at)];
  const playlist = rowsForPaths(paths, state.playlist);
  return {
    next: { playlistPaths: paths, playlist, currentIndex: state.currentIndex },
    path,
    item: playlist[at]!,
  };
}

/** Replace the path at `index` with `path`. */
export function replacePath(state: PlaylistState, index: number, path: string): PlaylistState {
  const paths = [...state.playlistPaths];
  paths[index] = path;
  return {
    playlistPaths: paths,
    playlist: rowsForPaths(paths, state.playlist),
    currentIndex: state.currentIndex,
  };
}

export type ReplaceOp = { op: "replace"; old: string; new: string };

/** Rename the section starting at row `id`, in its start and closing marker. */
export function renameSection(
  state: PlaylistState,
  id: string,
  name: string,
): { next: PlaylistState; ops: ReplaceOp[] } | null {
  const start = state.playlist.findIndex((item) => item.id === id);
  if (start < 0 || !sanitizeSectionName(name)) return null;
  if (parsePlaylistMarker(state.playlistPaths[start]!)?.kind !== "section") return null;
  const ends = [...sectionEnds(state.playlistPaths)]
    .filter(([, s]) => s === start)
    .map(([end]) => end);
  const paths = [...state.playlistPaths];
  const ops: ReplaceOp[] = [];
  for (const index of [start, ...ends]) {
    const next = renameSectionMarker(paths[index]!, name);
    if (next === paths[index]) continue;
    ops.push({ op: "replace", old: paths[index]!, new: next });
    paths[index] = next;
  }
  if (ops.length === 0) return null;
  return {
    next: {
      playlistPaths: paths,
      playlist: rowsForPaths(paths, state.playlist),
      currentIndex: state.currentIndex,
    },
    ops,
  };
}
