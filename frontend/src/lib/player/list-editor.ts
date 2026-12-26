/**
 * Edits of one Syncplay playlist, applied optimistically to its state and
 * sent to the backend. The list's state, writes and follow-ups come from an
 * io object, so that the main playlist and other lists share the same edits.
 */
import {
  insertPath,
  listedPathIndex,
  moveRowsTo,
  nextEpisodeInsertIndex,
  removeRows,
  renameSection,
  reorderRows,
  replacePath,
  restoreRows,
  rowIndices,
  type PathAdd,
  type PlaylistState,
  type RemovedRow,
  type RowsMove,
} from "./playlist-edits.ts";
import { moveWithSections, wrapInSection } from "./playlist-markers.ts";
import type { MediaItem } from "./types.ts";

export type ListState = PlaylistState;

export type PlaylistOp = Record<string, unknown>;

export type ListEditorIo = {
  get(): ListState;
  set(next: ListState): void;
  /** Incremental ops, as for POST /api/syncplay_playlist. */
  sendOps(ops: PlaylistOp[]): void;
  /** Full replace of the list. */
  sendFull(paths: string[]): void;
  /** Called with the new current index after a removal or restore (main: grantPlaylistIndexTrust). */
  onIndexChanged?(index: number): void;
  /** Called after rows were added or replaced (main: enrichPlaylistTitles). */
  onAdded?(): void;
  /** Whether row `index` was already played; by default, when it lies above the current index. */
  rowPlayed?(state: ListState, index: number): boolean;
};

export type ListEditor = {
  /**
   * Move rows as one block, `to` being the destination index in the list
   * *after* the moved rows are removed (0 = before the first remaining row).
   */
  reorderMany(ids: string[], to: number): void;
  /**
   * Move rows that include whole sections as one block, `to` counted as for
   * `reorderMany`, adding the closing markers that keep every section's rows.
   */
  moveWithSections(ids: string[], to: number): void;
  /**
   * Wrap the rows in a new section named `name`, moved to the first of them,
   * or insert an empty section in front of index `at`.
   * Returns false when nothing was changed.
   */
  insertSection(name: string, ids: string[], at?: number): boolean;
  /** Remove rows in one write. Returns the removed rows, for Undo. */
  removeMany(ids: string[]): RemovedRow[] | null;
  /** Undo of `removeMany`: re-insert the rows at their former indices. */
  restoreRows(rows: RemovedRow[]): void;
  /** Append a path. */
  add(input: string): MediaItem | null;
  /** Insert a path at index (clamped). Basename-only for local files is the caller's job. */
  insertAt(index: number, input: string): MediaItem | null;
  /** Insert a path at index (clamped), or move the row already holding it there instead. */
  placeAt(index: number, input: string): PathAdd;
  /**
   * Add the next episode of row `id` below it, or at the end when that row was already played.
   * Below the row, an episode already in the list is moved there instead.
   */
  addAfterRow(id: string, input: string): PathAdd;
  /** Replace the line of row `id` with a new raw string; a blank one removes the row. */
  updateItem(id: string, nextRaw: string): void;
  /**
   * Rename the section starting at row `id`, in its start and closing marker.
   * Returns false when nothing was changed.
   */
  renameSection(id: string, name: string): boolean;
};

export function createListEditor(io: ListEditorIo): ListEditor {
  const applyRowsMove = (move: RowsMove | null): void => {
    if (!move) return;
    io.set(move.next);
    io.sendOps([{ op: "move_paths", paths: move.paths, to: move.to }]);
  };

  const applyOrder = (state: ListState, order: (number | string)[]): void => {
    const next = reorderRows(state, order);
    io.set(next);
    io.sendFull(next.playlistPaths);
  };

  const editor: ListEditor = {
    reorderMany: (ids, to) => applyRowsMove(moveRowsTo(io.get(), ids, to)),

    moveWithSections: (ids, to) => {
      const state = io.get();
      const moving = rowIndices(state, ids);
      if (moving.size === 0) return;
      const order = moveWithSections(state.playlistPaths, moving, to);
      if (order.every((e, i) => e === i)) return;
      applyOrder(state, order);
    },

    insertSection: (name, ids, at) => {
      const state = io.get();
      if (!name.trim()) return false;
      const order = wrapInSection(state.playlistPaths, rowIndices(state, ids), name, at);
      if (!order) return false;
      applyOrder(state, order);
      return true;
    },

    removeMany: (ids) => {
      const removal = removeRows(io.get(), ids);
      if (!removal) return null;
      // Hold the rebound index until the server rebinds current-by-path.
      io.onIndexChanged?.(removal.next.currentIndex);
      io.set(removal.next);
      io.sendOps([{ op: "remove", paths: removal.removed }]);
      return removal.rows;
    },

    restoreRows: (rows) => {
      const restore = restoreRows(io.get(), rows);
      if (!restore) return;
      io.onIndexChanged?.(restore.next.currentIndex);
      io.set(restore.next);
      // Incremental adds, not a full replace, so concurrent edits of other clients survive.
      io.sendOps(restore.inserted.map((row) => ({ op: "add", paths: [row.path], at: row.index })));
      io.onAdded?.();
    },

    add: (input) => {
      const state = io.get();
      const insertion = insertPath(state, state.playlistPaths.length, input);
      if (!insertion) return null;
      io.set(insertion.next);
      io.sendOps([{ op: "add", paths: [insertion.path] }]);
      io.onAdded?.();
      return insertion.item;
    },

    insertAt: (index, input) => {
      const insertion = insertPath(io.get(), index, input);
      if (!insertion) return null;
      io.set(insertion.next);
      io.sendFull(insertion.next.playlistPaths);
      io.onAdded?.();
      return insertion.item;
    },

    addAfterRow: (id, input) => {
      const state = io.get();
      const rowIndex = state.playlist.findIndex((item) => item.id === id);
      const length = state.playlistPaths.length;
      const played = io.rowPlayed?.(state, rowIndex) ?? rowIndex < state.currentIndex;
      const index = nextEpisodeInsertIndex(rowIndex, played, length);
      if (rowIndex < 0 || index === length) return editor.add(input) ? "added" : null;
      return editor.placeAt(index, input);
    },

    placeAt: (index, input) => {
      const state = io.get();
      const existing = listedPathIndex(state.playlistPaths, input.trim());
      if (existing < 0) return editor.insertAt(index, input) ? "added" : null;
      // `moveRowsTo` counts the target among the rows without the moved one.
      const to = existing < index ? index - 1 : index;
      const move = moveRowsTo(state, [state.playlist[existing]!.id], to);
      if (!move) return null;
      applyRowsMove(move);
      return "moved";
    },

    updateItem: (id, nextRaw) => {
      const state = io.get();
      const index = state.playlist.findIndex((item) => item.id === id);
      if (index < 0) return;
      const trimmed = nextRaw.trim();
      if (!trimmed) {
        editor.removeMany([id]);
        return;
      }
      const prevPath = state.playlistPaths[index]!;
      io.set(replacePath(state, index, trimmed));
      io.sendOps([{ op: "replace", old: prevPath, new: trimmed }]);
      io.onAdded?.();
    },

    renameSection: (id, name) => {
      const rename = renameSection(io.get(), id, name);
      if (!rename) return false;
      io.set(rename.next);
      io.sendOps(rename.ops);
      return true;
    },
  };
  return editor;
}
