/**
 * Decides when the AniList match of a playlist row is asked for.
 * The backend matches a link to a video site through its looked-up title,
 * so an answer from before the title was known says nothing.
 */

import type { MediaItem } from "./types.ts";

type LinkFields = Pick<MediaItem, "videoLink" | "titleResolved">;
type TitleFields = Pick<MediaItem, "title" | "episodeLabel">;

/** False for a video link whose title is not known. */
export function canMatch(item: LinkFields): boolean {
  return !item.videoLink || item.titleResolved === true;
}

/**
 * What the row shows of the known title of a video link, to tell whether that title changed.
 * The title of a matched link is only the series, so the episode belongs to it.
 */
export function shownLinkTitle(item: LinkFields & TitleFields): string | undefined {
  if (!item.videoLink || !item.titleResolved) return undefined;
  return [item.title, item.episodeLabel].filter(Boolean).join("\n");
}

/** Whether a video link shows another title than the one its `prior` match was asked with. */
export function linkTitleChanged(
  item: LinkFields & TitleFields,
  prior: { linkTitle?: string } | undefined,
): boolean {
  const shown = shownLinkTitle(item);
  return shown !== undefined && shown !== prior?.linkTitle;
}

/**
 * One row per source. The lists that hold a link are updated one after another,
 * so the row that knows most about it wins, and the first of equals.
 */
export function rowsBySource(items: MediaItem[]): Map<string, MediaItem> {
  const rows = new Map<string, MediaItem>();
  for (const item of items) {
    const known = rows.get(item.source);
    const knowsMore = item.titleResolved || (item.videoLink && !known?.videoLink);
    if (!known || (knowsMore && !known.titleResolved)) rows.set(item.source, item);
  }
  return rows;
}
