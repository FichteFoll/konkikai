/**
 * Playlist color hints from AniList list progress and episode order.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */
import { parsePlaylistMarker } from "./playlist-markers.ts";
import type { MediaItem } from "./types.ts";

/** Parse EP08 / E21 style labels to a number. */
export function episodeNumberFromLabel(label?: string | null): number | null {
  if (!label) return null;
  const m = label.match(/(?:EP|E)\s*0*(\d{1,4})\b/i) || label.match(/^\s*0*(\d{1,4})\s*$/);
  if (!m) return null;
  const n = Number(m[1]);
  return Number.isFinite(n) && n >= 1 ? n : null;
}

/**
 * Episode numbers of the same aniparse series that participate in an inversion
 * in playlist order (foreign shows in between ignored). Example:
 * 2,3,6,5,9,8,12 → warn on 6,5,9,8 (12 is fine).
 * No-op without both a series title and a numeric episode.
 */
export function episodeOrderWarningIds(items: MediaItem[]): Set<string> {
  const groups = new Map<string, { id: string; ep: number }[]>();
  for (const it of items) {
    const ep = episodeNumberFromLabel(it.episodeLabel);
    const title = (it.title || "").trim();
    if (ep == null || !title || !it.episodeLabel) continue;
    const key = title.toLowerCase();
    let arr = groups.get(key);
    if (!arr) {
      arr = [];
      groups.set(key, arr);
    }
    arr.push({ id: it.id, ep });
  }
  const bad = new Set<string>();
  for (const entries of groups.values()) {
    if (entries.length < 2) continue;
    for (let i = 0; i < entries.length; i++) {
      for (let j = i + 1; j < entries.length; j++) {
        if (entries[i].ep > entries[j].ep) {
          bad.add(entries[i].id);
          bad.add(entries[j].id);
        }
      }
    }
  }
  return bad;
}

export type AnilistListTone = "red" | "orange" | "yellow" | "green" | "blue" | null;

export const ANILIST_TONE_CLASS: Record<Exclude<AnilistListTone, null>, string> = {
  red: "text-al-red",
  orange: "text-al-orange",
  yellow: "text-al-yellow",
  green: "text-al-green",
  blue: "text-al-blue",
};

/** Colors the show-status bar at the left edge of Up next rows, which have no grip to color. */
export const ANILIST_TONE_BAR_CLASS: Record<Exclude<AnilistListTone, null>, string> = {
  red: "bg-al-red",
  orange: "bg-al-orange",
  yellow: "bg-al-yellow",
  green: "bg-al-green",
  blue: "bg-al-blue",
};

export const ANILIST_EPISODE_TONE_MEANING: Record<"red" | "yellow" | "green" | "blue", string> = {
  red: "Not watched yet, but above the current item, so it was skipped",
  yellow: "Playing the queue up to here misses episodes you have not watched yet",
  green: "Next episode for AniList",
  blue: "Already watched, and queued after the current item",
};

export const ANILIST_TITLE_TONE_MEANING: Record<"red" | "orange" | "yellow" | "blue", string> = {
  red: "Dropped",
  orange: "Not on your list",
  yellow: "Completed",
  blue: "Paused or planning",
};

export const ANILIST_TITLE_DEFAULT_MEANING = "Watching or rewatching";

/** Episode number color relative to AniList progress + playlist position. */
export function anilistEpisodeTone(
  ep: number,
  progress: number | null | undefined,
  opts: {
    aboveCurrent: boolean;
    isCurrent: boolean;
    /** Positions of this show's episodes in the playlist. */
    epPositions?: Array<{ ep: number; index: number }> | null;
    thisIndex?: number;
    currentIndex?: number;
  },
): AnilistListTone {
  if (progress == null || !Number.isFinite(progress)) return null;
  const p = progress as number;
  const thisIndex = opts.thisIndex ?? -1;
  const currentIndex = opts.currentIndex ?? -1;
  const positions = opts.epPositions;

  /**
   * Highlight (red/yellow) only when there is a real ordering problem:
   * some episode k with progress < k < ep is missing from the path between
   * the currently playing row and this row.
   *
   * Avoid highlight only if every intermediate k appears at an index j with
   * j < thisIndex and j >= currentIndex (i.e. between current and this).
   */
  const shouldHighlightGap = (target: number): boolean => {
    if (target <= p + 1) return false;
    if (!positions || positions.length === 0) return true;
    for (let k = p + 1; k < target; k++) {
      const locs = positions.filter((x) => x.ep === k);
      if (locs.length === 0) return true;
      if (currentIndex < 0 || thisIndex < 0) {
        if (!locs.some((x) => x.index < thisIndex)) return true;
        continue;
      }
      if (thisIndex <= currentIndex) return true;
      if (!locs.some((x) => x.index >= currentIndex && x.index < thisIndex)) return true;
    }
    return false;
  };

  // Nothing lies between the current row and itself, so any gap is unfilled.
  // Another copy of the current episode is colored like the current row.
  const currentEp = positions?.find((x) => x.index === currentIndex)?.ep;
  // Once AniList counts the current episode, it shows plain.
  if (opts.isCurrent || ep === currentEp) {
    if (p >= ep) return null;
    return p === ep - 1 ? "green" : "yellow";
  }
  // Every unwatched episode above the current row was jumped over,
  // including the next one for AniList.
  if (opts.aboveCurrent) return p < ep ? "red" : null;
  if (p >= ep) return "blue";
  if (p === ep - 1) return "green";
  if (p < ep - 1 && shouldHighlightGap(ep)) return "yellow";
  return null;
}

/** Show-title color from MediaList status. */
export function anilistTitleTone(
  inList: boolean | undefined,
  status: string | null | undefined,
  matched: boolean | undefined,
): AnilistListTone {
  if (!matched) return null;
  // Wait until list_status responds before painting "not on list"
  if (inList === undefined) return null;
  if (!inList) return "orange";
  const s = (status || "").toUpperCase();
  if (s === "DROPPED") return "red";
  if (s === "COMPLETED") return "yellow";
  // Watching (CURRENT) / REPEATING = normal text — the common case
  if (s === "PAUSED" || s === "PLANNING") return "blue";
  return null;
}

export type EpisodePosition = { ep: number; index: number };

/**
 * Playlist positions of each AniList show's episodes, for order-aware gap detection.
 * Only the backend's target episodes count, never a label's.
 */
export function episodePositionsByMedia(
  items: MediaItem[],
  infoBySource: Record<string, { mediaId?: number; effectiveEpisode?: number } | undefined>,
): Map<number, EpisodePosition[]> {
  const positions = new Map<number, EpisodePosition[]>();
  items.forEach((it, index) => {
    const info = infoBySource[it.source];
    const mid = info?.mediaId;
    const ep = info?.effectiveEpisode;
    if (mid == null || ep == null) return;
    let arr = positions.get(mid);
    if (!arr) {
      arr = [];
      positions.set(mid, arr);
    }
    arr.push({ ep, index });
  });
  return positions;
}

/**
 * Episode number color of a playlist row, shared by the playlist and Up next
 * so that a row shows the same color in both.
 */
export function rowEpisodeTone(
  info:
    | { inList?: boolean; effectiveEpisode?: number; progress?: number | null; mediaId?: number }
    | undefined,
  index: number,
  currentIndex: number,
  positions: Map<number, EpisodePosition[]>,
): AnilistListTone {
  if (!info?.inList || info.effectiveEpisode == null) return null;
  return anilistEpisodeTone(info.effectiveEpisode, info.progress ?? null, {
    aboveCurrent: currentIndex >= 0 && index < currentIndex,
    isCurrent: index === currentIndex,
    epPositions: info.mediaId != null ? (positions.get(info.mediaId) ?? null) : null,
    thisIndex: index,
    currentIndex,
  });
}

export type AnilistTooltipInfo = {
  matched: boolean;
  deferred?: boolean;
  inList?: boolean;
  progress?: number | null;
  status?: string | null;
  episodes?: number | null;
};

function isEpisodeTone(
  tone: AnilistListTone | undefined,
): tone is keyof typeof ANILIST_EPISODE_TONE_MEANING {
  return tone != null && tone in ANILIST_EPISODE_TONE_MEANING;
}

function anilistEpisodeStatusText(info: AnilistTooltipInfo | undefined): string {
  if (!info) return "AniList: not looked up yet";
  if (info.deferred) return "AniList: lookup deferred, retrying";
  if (!info.matched) return "AniList: no match";
  if (info.inList === undefined) return "AniList: list status not loaded";
  if (!info.inList) return "AniList: not on list";
  return `AniList: ${info.progress ?? 0}/${info.episodes ?? "?"} (${info.status ?? "unknown"})`;
}

/** Tooltip text of an episode number: why the AniList hint looks as it does. */
export function anilistEpisodeTooltip(
  info: AnilistTooltipInfo | undefined,
  tone?: AnilistListTone,
): string {
  const text = anilistEpisodeStatusText(info);
  return isEpisodeTone(tone) ? `${text}\n${ANILIST_EPISODE_TONE_MEANING[tone]}` : text;
}

const LIST_STATUS_LABEL: Record<string, string> = {
  REPEATING: "rewatching",
  COMPLETED: "completed",
  DROPPED: "dropped",
  PAUSED: "paused",
  PLANNING: "planning",
};

/** Tooltip text of a show title: its list status, unless that is the expected "watching". */
export function anilistTitleTooltip(info: AnilistTooltipInfo | undefined): string | undefined {
  if (!info?.matched || info.inList === undefined) return undefined;
  if (!info.inList) return "AniList: not on your list";
  const status = info.status ?? "";
  if (status === "CURRENT") return undefined;
  return `AniList: ${LIST_STATUS_LABEL[status] ?? (status.toLowerCase() || "unknown")}`;
}

export type SubplaylistSequence = {
  /** The combined rows: unmatched played rows, the main playlist, the other unmatched sub rows. */
  items: MediaItem[];
  /** Index of the main playlist's current row in `items`, -1 without one. */
  currentIndex: number;
  /** Index in `items` that rates each sub row, by sub row id. */
  indexBySubId: Map<string, number>;
};

/**
 * The sequence a sub-playlist row is rated against (R15): a row whose entry is in main
 * takes that copy's position. Main rows keep their indices, markers included,
 * so `mainCurrentIndex` and `mainIndexBySubId` index into `main` as given.
 */
export function subplaylistSequence(opts: {
  main: MediaItem[];
  mainCurrentIndex: number;
  sub: MediaItem[];
  /** Ids of sub rows inside the played section. */
  playedIds: ReadonlySet<string>;
  /** Index of the main row with the same entry, by sub row id. */
  mainIndexBySubId: ReadonlyMap<string, number>;
}): SubplaylistSequence {
  const { main, sub, playedIds, mainIndexBySubId } = opts;
  const rows = sub.filter(
    (it) => !mainIndexBySubId.has(it.id) && parsePlaylistMarker(it.source) == null,
  );
  const prefix = rows.filter((it) => playedIds.has(it.id));
  const suffix = rows.filter((it) => !playedIds.has(it.id));
  const items = [...prefix, ...main, ...suffix];

  const indexBySubId = new Map<string, number>();
  prefix.forEach((it, i) => indexBySubId.set(it.id, i));
  suffix.forEach((it, i) => indexBySubId.set(it.id, prefix.length + main.length + i));
  for (const [id, mainIndex] of mainIndexBySubId) {
    indexBySubId.set(id, prefix.length + mainIndex);
  }
  const currentIndex = opts.mainCurrentIndex < 0 ? -1 : prefix.length + opts.mainCurrentIndex;
  return { items, currentIndex, indexBySubId };
}
