/**
 * Playlist color hints from AniList list progress and episode order.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */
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

export type AnilistListTone = "red" | "orange" | "green" | "yellow" | "muted" | null;

export const ANILIST_TONE_CLASS: Record<Exclude<AnilistListTone, null>, string> = {
  // Episode-order / gap tones (titles use muted for not-on-list)
  red: "text-rose-400 dark:text-rose-300",
  orange: "text-yellow-500 dark:text-yellow-300",
  green: "text-emerald-600 dark:text-emerald-400",
  yellow: "text-blue-600 dark:text-blue-400",
  // Matched on AniList but not on the user's list — greyed, still readable
  muted: "text-muted-foreground/75 dark:text-muted-foreground/70",
};

export const ANILIST_EPISODE_TONE_MEANING: Record<"red" | "orange" | "green" | "yellow", string> = {
  red: "Above the current item, but earlier unwatched episodes are not queued before it",
  orange: "Playing it skips unwatched episodes that are not queued before it",
  green: "Next episode for AniList, or the current item when it is already counted",
  yellow: "Already watched",
};

export const ANILIST_TITLE_TONE_MEANING: Record<"muted" | "orange" | "green" | "yellow", string> = {
  muted: "Not on your list",
  orange: "Dropped",
  green: "Completed",
  yellow: "Paused or planning",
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
   * Highlight (red/orange) only when there is a real ordering problem:
   * some episode k with progress < k < ep is missing from the path between
   * the currently playing row and this row.
   *
   * Avoid highlight only if every intermediate k appears at an index j with
   * j < thisIndex and j >= currentIndex (i.e. between current and this, when
   * this is after current). When this is at/above current, intermediates
   * cannot satisfy that window — keep the highlight for wrong order/skips.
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
      if (thisIndex > currentIndex) {
        // Later in queue: intermediates must sit between current and this
        if (!locs.some((x) => x.index >= currentIndex && x.index < thisIndex)) {
          return true;
        }
      } else {
        // At or above current: always highlight gaps (order/skip warning)
        return true;
      }
    }
    return false;
  };

  if (opts.aboveCurrent) {
    if (p < ep && shouldHighlightGap(ep)) return "red";
    return null;
  }
  if (opts.isCurrent) {
    if (p === ep - 1 || p >= ep) return "green";
    if (p < ep - 1 && shouldHighlightGap(ep)) return "orange";
    if (p < ep - 1) return null;
    return "green";
  }
  // Already watched → blue (former yellow)
  if (p >= ep) return "yellow";
  if (p === ep - 1) return "green";
  if (p < ep - 1 && shouldHighlightGap(ep)) return "orange";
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
  // Matched on AniList but not on the user's list — muted, not red (red = missing file).
  if (!inList) return "muted";
  const s = (status || "").toUpperCase();
  if (s === "DROPPED") return "orange";
  if (s === "COMPLETED") return "green";
  // Watching (CURRENT) / REPEATING = normal text — the common case
  if (s === "PAUSED" || s === "PLANNING") return "yellow";
  return null;
}

export type EpisodePosition = { ep: number; index: number };

/** Playlist positions of each AniList show's episodes, for order-aware gap detection. */
export function episodePositionsByMedia(
  items: MediaItem[],
  infoBySource: Record<string, { mediaId?: number; effectiveEpisode?: number } | undefined>,
): Map<number, EpisodePosition[]> {
  const positions = new Map<number, EpisodePosition[]>();
  items.forEach((it, index) => {
    const info = infoBySource[it.source];
    const mid = info?.mediaId;
    const ep = info?.effectiveEpisode ?? episodeNumberFromLabel(it.episodeLabel);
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
  CURRENT: "watching",
  REPEATING: "rewatching",
  COMPLETED: "completed",
  DROPPED: "dropped",
  PAUSED: "paused",
  PLANNING: "planning",
};

/** Tooltip text of a show title: the list status behind its color. */
export function anilistTitleTooltip(info: AnilistTooltipInfo | undefined): string | undefined {
  if (!info?.matched || info.inList === undefined) return undefined;
  if (!info.inList) return "AniList: not on your list";
  const status = info.status ?? "";
  return `AniList: ${LIST_STATUS_LABEL[status] ?? (status.toLowerCase() || "unknown")}`;
}
