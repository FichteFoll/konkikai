/**
 * Sub-playlists: the snapshot of `GET /api/subplaylists` and the `subplaylists` topic,
 * the entry identity shared with the backend, the derived row states,
 * and the playlist ops of edits across lists.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */
import type { ParseDisplay } from "./api.ts";
import type { PlaylistOp } from "./list-editor.ts";
import {
  isQueueActionForAppended,
  parsePlaylistMarker,
  playlistRegion,
  sectionBlock,
} from "./playlist-markers.ts";

export type SubplaylistsState = "off" | "disabled" | "connecting" | "ready";

export type SubplaylistContents = {
  playlist: string[];
  displays: Record<string, ParseDisplay | null>;
};

export type SubplaylistsSnapshot = {
  state: SubplaylistsState;
  /** Why the state is `disabled`: `room_name_too_long` or `metadata_foreign`. */
  reason: string | null;
  room: string;
  /** False when the server forgets empty rooms, and the sub-playlists with them. */
  persistent: boolean;
  maxRoomNameLength: number;
  /** Whether the room's metadata room holds anything. */
  hasMetadata: boolean;
  lists: { id: string; name: string }[];
  playedRule: { positionPercent: number; playedPercent: number };
  /** Every sub-playlist the backend holds a connection to, by id. */
  contents: Record<string, SubplaylistContents>;
  /** Listed sub-playlists whose contents the backend does not hold yet. */
  loading: string[];
};

/** The reserved name of the section that played entries are moved into. */
export const PLAYED_SECTION = "played";

export const EMPTY_SUBPLAYLISTS: SubplaylistsSnapshot = {
  state: "off",
  reason: null,
  room: "",
  persistent: true,
  maxRoomNameLength: 35,
  hasMetadata: false,
  lists: [],
  playedRule: { positionPercent: 50, playedPercent: 25 },
  contents: {},
  loading: [],
};

const STATES: readonly SubplaylistsState[] = ["off", "disabled", "connecting", "ready"];

type Json = Record<string, unknown>;

function isObject(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

function finiteOr(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

function parseLists(value: unknown): SubplaylistsSnapshot["lists"] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((list) =>
    isObject(list) && typeof list.id === "string" && typeof list.name === "string"
      ? [{ id: list.id, name: list.name }]
      : [],
  );
}

function parseContents(value: unknown): SubplaylistsSnapshot["contents"] {
  if (!isObject(value)) return {};
  const contents: SubplaylistsSnapshot["contents"] = {};
  for (const [id, entry] of Object.entries(value)) {
    if (!isObject(entry) || !Array.isArray(entry.playlist)) continue;
    contents[id] = {
      playlist: strings(entry.playlist),
      displays: isObject(entry.displays)
        ? (entry.displays as Record<string, ParseDisplay | null>)
        : {},
    };
  }
  return contents;
}

/** The snapshot of the backend's payload, each malformed part replaced by its empty value. */
export function parseSubplaylistsSnapshot(data: unknown): SubplaylistsSnapshot {
  if (!isObject(data)) return EMPTY_SUBPLAYLISTS;
  const empty = EMPTY_SUBPLAYLISTS;
  const rule = isObject(data.played_rule) ? data.played_rule : {};
  return {
    state: STATES.includes(data.state as SubplaylistsState)
      ? (data.state as SubplaylistsState)
      : "off",
    reason: typeof data.reason === "string" ? data.reason : null,
    room: typeof data.room === "string" ? data.room : empty.room,
    persistent: typeof data.persistent === "boolean" ? data.persistent : empty.persistent,
    maxRoomNameLength: finiteOr(data.max_room_name_length, empty.maxRoomNameLength),
    hasMetadata: data.has_metadata === true,
    lists: parseLists(data.lists),
    playedRule: {
      positionPercent: finiteOr(rule.position_percent, empty.playedRule.positionPercent),
      playedPercent: finiteOr(rule.played_percent, empty.playedRule.playedPercent),
    },
    contents: parseContents(data.contents),
    loading: strings(data.loading),
  };
}

/**
 * What makes two playlist entries the same, as the backend's `entry_key`:
 * a network path by its exact string, a local path by its base name.
 * Markers and blank entries have no key.
 */
export function entryKey(path: string): string | null {
  const s = path.trim();
  if (!s || parsePlaylistMarker(s)) return null;
  if (s.includes("://") || s.includes("@")) return s;
  const base = s.replace(/\\/g, "/").replace(/\/+$/, "").split("/").pop();
  return base || null;
}

export type SubRowStates = {
  /** A copy of the entry is in the main playlist at or after its current item, outside the played section. */
  queued: boolean[];
  /** The row lies in the played section, its markers included. */
  inPlayed: boolean[];
  /** The first main playlist index with the same entry. */
  mainIndex: (number | null)[];
};

/** The line indices of the played section, its markers included. */
export function playedSectionRows(lines: readonly string[]): Set<number> {
  const start = lines.findIndex((line) => {
    const marker = parsePlaylistMarker(line);
    return marker?.kind === "section" && marker.name === PLAYED_SECTION;
  });
  return new Set(start < 0 ? [] : sectionBlock(lines, start));
}

/**
 * The line indices "Move to ..." and "Copy to ..." take for the `selected` ones, in list order:
 * a selected section start brings its rows and closing marker along,
 * while the played section's markers stay where they are.
 */
export function transferIndices(lines: readonly string[], selected: ReadonlySet<number>): number[] {
  const played = lines.findIndex((line) => {
    const marker = parsePlaylistMarker(line);
    return marker?.kind === "section" && marker.name === PLAYED_SECTION;
  });
  const playedMarkers = new Set(
    played < 0
      ? []
      : sectionBlock(lines, played).filter((index) => parsePlaylistMarker(lines[index]!) !== null),
  );
  const out = new Set<number>();
  for (const index of selected) {
    if (playedMarkers.has(index)) continue;
    if (parsePlaylistMarker(lines[index] ?? "")?.kind === "section") {
      for (const member of sectionBlock(lines, index)) out.add(member);
    } else {
      out.add(index);
    }
  }
  return [...out].sort((a, b) => a - b);
}

/** The derived state of each row of a sub-playlist against the main playlist. */
export function subRowStates(
  subPaths: readonly string[],
  mainPaths: readonly string[],
  mainCurrentIndex: number,
): SubRowStates {
  const queueFrom = Math.max(mainCurrentIndex, 0);
  const mainIndexByKey = new Map<string, number>();
  const queuedKeys = new Set<string>();
  mainPaths.forEach((path, index) => {
    const key = entryKey(path);
    if (key === null) return;
    if (!mainIndexByKey.has(key)) mainIndexByKey.set(key, index);
    if (index >= queueFrom) queuedKeys.add(key);
  });
  const played = playedSectionRows(subPaths);
  const keys = subPaths.map(entryKey);
  const mainIndex = keys.map((key) => (key === null ? null : (mainIndexByKey.get(key) ?? null)));
  const inPlayed = subPaths.map((_, index) => played.has(index));
  const queued = keys.map((key, row) => !inPlayed[row] && key !== null && queuedKeys.has(key));
  return { queued, inPlayed, mainIndex };
}

/** A sub-playlist that also holds an entry; `played` when it holds it only in its played section. */
export type SubplaylistMembership = { id: string; name: string; played: boolean };

/**
 * For each main playlist path, the sub-playlists in `lists` (tab order) holding the same entry.
 * Markers and blank paths are in none.
 */
export function subplaylistMemberships(
  mainPaths: readonly string[],
  lists: readonly { id: string; name: string; paths: readonly string[] }[],
): SubplaylistMembership[][] {
  // Per list, each held entry key mapped to whether all its copies are in the played section.
  const held = lists.map((list) => {
    const played = playedSectionRows(list.paths);
    const onlyPlayed = new Map<string, boolean>();
    list.paths.forEach((path, index) => {
      const key = entryKey(path);
      if (key === null) return;
      onlyPlayed.set(key, (onlyPlayed.get(key) ?? true) && played.has(index));
    });
    return onlyPlayed;
  });
  return mainPaths.map((path) => {
    const key = entryKey(path);
    if (key === null) return [];
    return lists.flatMap((list, i) => {
      const played = held[i]!.get(key);
      return played === undefined ? [] : [{ id: list.id, name: list.name, played }];
    });
  });
}

export type SubplaylistBadge = { label: string; title: string; played: boolean };

function membershipBadge(names: readonly string[], played: boolean): SubplaylistBadge {
  const more = names.length > 1 ? ` +${names.length - 1}` : "";
  const lists = names.length > 1 ? "sub-playlists" : "sub-playlist";
  const quotedNames = names.map((name) => `"${name}"`).join(", ");
  return {
    label: `${names[0]}${more}`,
    title: `${played ? "Played" : "Also"} in the ${lists} ${quotedNames}`,
    played,
  };
}

/** The badges of a main playlist row: the unplayed memberships first, the played ones second. */
export function subplaylistBadges(
  memberships: readonly SubplaylistMembership[],
): SubplaylistBadge[] {
  return [false, true].flatMap((played) => {
    const names = memberships.filter((m) => m.played === played).map((m) => m.name);
    return names.length > 0 ? [membershipBadge(names, played)] : [];
  });
}

/**
 * The list to show for the stored selection: a listed sub-playlist, else the main playlist.
 * While the metadata is still connecting the stored id is kept, so a reload does not lose it.
 */
export function resolveSelectedList(
  stored: string | null,
  snapshot: SubplaylistsSnapshot,
): "main" | string {
  if (stored === null || stored === "main") return "main";
  if (snapshot.state === "connecting") return stored;
  return snapshot.lists.some((list) => list.id === stored) ? stored : "main";
}

const ACTION_ERROR_TEXTS: Record<string, string> = {
  invalid_name: "A name needs 1 to 60 characters on one line",
  invalid_order: "The sub-playlists changed meanwhile, try again",
  unknown_list: "This sub-playlist no longer exists",
  id_taken: "Could not restore: another sub-playlist took its place",
  unavailable: "Sub-playlists are not available right now",
  subplaylist_unavailable: "Could not reach the sub-playlist's room, try again",
};

/** A readable text for an `error` code of `POST /api/subplaylists` or a sub-playlist edit. */
export function actionErrorText(error: string): string {
  return ACTION_ERROR_TEXTS[error] ?? `The sub-playlist change failed (${error})`;
}

/** Where "Play next" or "Queue" puts a copy; `auto` queues like rows added from the add sheet. */
export type PullMode = "next" | "queue" | "auto";

/** What a sub-playlist row's "Play next", "Queue" or "Play now" asks for. */
export type PullAction = PullMode | "now";

/**
 * A pull into the main playlist: its rows `move` (main paths) and the new entries `add`,
 * in this order as one block at index `at` of the main playlist without the moved rows.
 */
export type PullPlan = { add: string[]; at: number; move: string[] };

/**
 * The main playlist index a copy pulled with `mode` goes to:
 * right after the playing row, or at the end of its region between markers.
 */
export function subplaylistAppendIndex(
  mainPaths: readonly string[],
  current: number,
  mode: PullMode,
): number {
  if (current < 0 || current >= mainPaths.length) return mainPaths.length;
  const queue =
    mode === "queue" || (mode === "auto" && isQueueActionForAppended(mainPaths, current));
  return queue ? playlistRegion(mainPaths, current)[1] : current + 1;
}

/**
 * How sub-playlist entries `paths` get into the main playlist.
 * An entry the main playlist already holds (by `entryKey`) has its copy moved there
 * instead of a second one added, since the main playlist keeps no duplicates;
 * the current row stays where it is. Markers are skipped.
 */
export function pullPlan(
  paths: readonly string[],
  mainPaths: readonly string[],
  current: number,
  mode: PullMode,
): PullPlan {
  const playing = current >= 0 && current < mainPaths.length ? current : -1;
  const mainIndexByKey = new Map<string, number>();
  mainPaths.forEach((path, index) => {
    const key = entryKey(path);
    if (key === null) return;
    const known = mainIndexByKey.get(key);
    // A queued copy wins over one above the current row.
    if (known === undefined || (known < playing && index >= playing)) {
      mainIndexByKey.set(key, index);
    }
  });
  const seen = new Set<string>();
  const add: string[] = [];
  const moved: number[] = [];
  for (const path of paths) {
    const key = entryKey(path);
    if (key === null || seen.has(key)) continue;
    seen.add(key);
    const index = mainIndexByKey.get(key);
    if (index === undefined) add.push(path);
    else if (index !== playing) moved.push(index);
  }
  const movedSet = new Set(moved);
  const rest = mainPaths.filter((_, index) => !movedSet.has(index));
  const restCurrent = playing < 0 ? -1 : playing - moved.filter((i) => i < playing).length;
  return {
    add,
    at: subplaylistAppendIndex(rest, restCurrent, mode),
    move: moved.map((index) => mainPaths[index]!),
  };
}

/** The main playlist ops of a pull: the moved copies first, the new entries behind them. */
export function pullOps(plan: PullPlan): PlaylistOp[] {
  const ops: PlaylistOp[] = [];
  if (plan.move.length > 0) ops.push({ op: "move_paths", paths: plan.move, to: plan.at });
  if (plan.add.length > 0) {
    ops.push({ op: "add", paths: plan.add, at: plan.at + plan.move.length });
  }
  return ops;
}

/** The main playlist after a pull, as `reorderRows` takes it: former indices and new paths. */
export function pullOrder(mainPaths: readonly string[], plan: PullPlan): (number | string)[] {
  const moving = new Set(plan.move);
  const rest = mainPaths.flatMap((path, index) => (moving.has(path) ? [] : [index]));
  const moved = plan.move.map((path) => mainPaths.indexOf(path));
  return [...rest.slice(0, plan.at), ...moved, ...plan.add, ...rest.slice(plan.at)];
}

/** An entry `remove_everywhere` removed, with its index before the removal. */
export type RemovedEntry = { list: string; index: number; path: string };

/**
 * Undo of `remove_everywhere`: re-add every entry at its former index,
 * the main playlist first, then each sub-playlist, ascending per list.
 */
export function restoreRemovedOps(removed: readonly RemovedEntry[]): PlaylistOp[] {
  const lists = [...new Set(["main", ...removed.map((entry) => entry.list)])];
  return lists.flatMap((list) =>
    removed
      .filter((entry) => entry.list === list)
      .sort((a, b) => a.index - b.index)
      .map((entry) => ({ op: "add", list, paths: [entry.path], at: entry.index })),
  );
}
