/**
 * Sub-playlists: the snapshot of `GET /api/subplaylists` and the `subplaylists` topic,
 * the entry identity shared with the backend, and the derived row states.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */
import type { ParseDisplay } from "./api.ts";
import { parsePlaylistMarker, sectionBlock } from "./playlist-markers.ts";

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
  /** Viewed lists whose contents are not there yet. */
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

function playedSectionRows(lines: readonly string[]): Set<number> {
  const start = lines.findIndex((line) => {
    const marker = parsePlaylistMarker(line);
    return marker?.kind === "section" && marker.name === PLAYED_SECTION;
  });
  return new Set(start < 0 ? [] : sectionBlock(lines, start));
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
