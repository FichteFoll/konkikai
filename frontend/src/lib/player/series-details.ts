/**
 * Labels and states of the now-playing Series tab.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */

import { canMatch } from "./link-match.ts";
import type { MediaItem } from "./types.ts";

export type SeriesState = "none" | "pending" | "unmatchable" | "unmatched" | "matched";

/**
 * `source` null: nothing playing. URL sources ("://") are unmatchable unless matched,
 * except for a video link in `item`, which can be matched by hand once its title is known.
 */
export function seriesState(
  source: string | null,
  info: { matched?: boolean; deferred?: boolean } | undefined,
  item?: Pick<MediaItem, "videoLink" | "titleResolved">,
): SeriesState {
  if (source === null) return "none";
  if (item && !canMatch(item)) return "unmatchable";
  if (!info || info.deferred) return "pending";
  if (info.matched) return "matched";
  if (item?.videoLink) return "unmatched";
  return source.includes("://") ? "unmatchable" : "unmatched";
}

function capitalize(word: string): string {
  return word.charAt(0).toUpperCase() + word.slice(1).toLowerCase();
}

/** "Fall 2024", or "2024" without a season; null without a year. */
export function seasonLabel(season: string | null, year: number | null): string | null {
  if (year == null) return null;
  return season ? `${capitalize(season)} ${year}` : String(year);
}

const AIRING_STATUS_LABELS: Record<string, string> = {
  FINISHED: "Finished",
  RELEASING: "Airing",
  NOT_YET_RELEASED: "Not yet aired",
  CANCELLED: "Cancelled",
  HIATUS: "On hiatus",
};

/** Label of AniList's `Media.status`; null when missing or unknown. */
export function airingStatusLabel(status: string | null): string | null {
  if (status == null) return null;
  return AIRING_STATUS_LABELS[status] ?? null;
}

/** Time until an event, counting a started minute as a whole one: "in 2d 4h", "in 3h 5m", "in 12m", "now". */
export function untilLabel(seconds: number): string {
  if (seconds <= 0) return "now";
  const totalMinutes = Math.ceil(seconds / 60);
  const days = Math.floor(totalMinutes / 1440);
  const hours = Math.floor((totalMinutes % 1440) / 60);
  const minutes = totalMinutes % 60;
  if (days > 0) return `in ${days}d ${hours}h`;
  if (hours > 0) return `in ${hours}h ${minutes}m`;
  return `in ${minutes}m`;
}

/** "Episode 7 of 12", "Episode 7" without a total, null without an episode. */
export function episodeOfLabel(
  episode: number | null | undefined,
  total: number | null | undefined,
): string | null {
  if (episode == null) return null;
  return total == null ? `Episode ${episode}` : `Episode ${episode} of ${total}`;
}

const LIST_STATUS_LABELS: Record<string, string> = {
  CURRENT: "Watching",
  REPEATING: "Rewatching",
  COMPLETED: "Completed",
  DROPPED: "Dropped",
  PAUSED: "Paused",
  PLANNING: "Planning",
};

/** "Watched 5 of 12 · Watching": the user's list progress and status. */
export function listProgressLabel(
  progress: number | null | undefined,
  total: number | null | undefined,
  status: string | null | undefined,
): string {
  const watched = total == null ? `Watched ${progress ?? 0}` : `Watched ${progress ?? 0} of ${total}`;
  if (!status) return watched;
  return `${watched} · ${LIST_STATUS_LABELS[status] ?? status}`;
}

/** The title in `language`; "parsed" has no AniList counterpart and shows `userPreferred`. */
export function detailsTitle(
  title: {
    romaji: string | null;
    english: string | null;
    native: string | null;
    userPreferred: string | null;
  },
  language: "parsed" | "english" | "romaji" | "native",
): string {
  const preferred = language === "parsed" ? null : title[language];
  return preferred || title.userPreferred || title.romaji || "";
}
