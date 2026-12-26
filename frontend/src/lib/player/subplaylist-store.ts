/**
 * Sub-playlist state: the backend's snapshot, the rows of every sub-playlist it holds,
 * the tab this browser shows, and an editor per sub-playlist.
 */
import { toast } from "sonner";
import { create } from "zustand";
import { konkikaiApi } from "./api";
import { createListEditor, type ListEditor, type ListState } from "./list-editor";
import { playlistFromPayload } from "./playlist-items";
import {
  actionErrorText,
  EMPTY_SUBPLAYLISTS,
  parseSubplaylistsSnapshot,
  playedSectionRows,
  resolveSelectedList,
  type SubplaylistsSnapshot,
} from "./subplaylists";
import type { MediaItem } from "./types";

const SELECTED_LIST_KEY = "konkikai-selected-playlist";

type SubplaylistStore = {
  snapshot: SubplaylistsSnapshot;
  /**
   * Rows per sub-playlist id, for every list in `snapshot.contents`.
   * Edits change them optimistically until the next snapshot replaces them,
   * so they, not `snapshot.contents`, are what a list shows.
   */
  items: Record<string, MediaItem[]>;
  /** The tab this browser selected; `resolveSelectedList` says which one to show. */
  selectedList: "main" | string;
  applySnapshot(data: unknown): void;
  selectList(list: "main" | string): void;
  /** The editor of sub-playlist `id`, the same object for every call with that id. */
  editorFor(id: string): ListEditor;
};

// Per browser tab, so that a reload keeps the tab while a new visit starts on the room's playlist.
function loadSelectedList(): "main" | string {
  try {
    return sessionStorage.getItem(SELECTED_LIST_KEY) || "main";
  } catch {
    return "main";
  }
}

function persistSelectedList(list: "main" | string): void {
  try {
    sessionStorage.setItem(SELECTED_LIST_KEY, list);
  } catch {
    /* private mode / quota */
  }
}

function itemsFromSnapshot(
  snapshot: SubplaylistsSnapshot,
  prev: Record<string, MediaItem[]>,
): Record<string, MediaItem[]> {
  const items: Record<string, MediaItem[]> = {};
  for (const [id, { playlist, displays }] of Object.entries(snapshot.contents)) {
    items[id] = playlistFromPayload(playlist, displays, prev[id] ?? []);
  }
  const ids = Object.keys(items);
  const unchanged =
    ids.length === Object.keys(prev).length && ids.every((id) => items[id] === prev[id]);
  return unchanged ? prev : items;
}

const editors = new Map<string, ListEditor>();

/**
 * Sends ops of a sub-playlist edit.
 * A refused edit changes nothing on the server, so no new snapshot would replace the rows
 * the editor already changed: the snapshot is fetched again instead.
 */
async function sendSubplaylistOps(ops: Record<string, unknown>[]): Promise<void> {
  try {
    const res = await konkikaiApi.applyPlaylistOpsResult(ops);
    if (!res.error) return;
    toast.error(actionErrorText(res.error));
  } catch {
    toast.error("Could not reach the backend");
  }
  try {
    useSubplaylistStore.getState().applySnapshot(await konkikaiApi.subplaylists());
  } catch {
    /* the event stream or the next poll brings it */
  }
}

function createSubplaylistEditor(id: string): ListEditor {
  const withList = (ops: Record<string, unknown>[]) => ops.map((op) => ({ ...op, list: id }));
  return createListEditor({
    get: (): ListState => {
      const playlist = useSubplaylistStore.getState().items[id] ?? [];
      return { playlist, playlistPaths: playlist.map((item) => item.source), currentIndex: -1 };
    },
    set: (next) =>
      useSubplaylistStore.setState((s) => ({ items: { ...s.items, [id]: next.playlist } })),
    sendOps: (ops) => void sendSubplaylistOps(withList(ops)),
    sendFull: (paths) => void sendSubplaylistOps([{ op: "set", files: paths, list: id }]),
    rowPlayed: (state, index) => playedSectionRows(state.playlistPaths).has(index),
  });
}

export const useSubplaylistStore = create<SubplaylistStore>((set, get) => ({
  snapshot: EMPTY_SUBPLAYLISTS,
  items: {},
  selectedList: loadSelectedList(),

  applySnapshot: (data) => {
    const snapshot = parseSubplaylistsSnapshot(data);
    set({ snapshot, items: itemsFromSnapshot(snapshot, get().items) });
  },

  selectList: (list) => {
    persistSelectedList(list);
    set({ selectedList: list });
  },

  editorFor: (id) => {
    let editor = editors.get(id);
    if (!editor) {
      editor = createSubplaylistEditor(id);
      editors.set(id, editor);
    }
    return editor;
  },
}));

/**
 * The list the playlist shows: the selected tab when it is a listed sub-playlist, else `"main"`.
 * The stored selection stays as it is, so its tab comes back once the list is listed again.
 */
export function useShownList(): "main" | string {
  return useSubplaylistStore((s) => {
    const list = resolveSelectedList(s.selectedList, s.snapshot);
    return s.snapshot.lists.some((l) => l.id === list) ? list : "main";
  });
}
