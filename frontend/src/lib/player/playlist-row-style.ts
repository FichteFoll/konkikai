import type { MediaItem } from "./types.ts";

const COVER_CLASS = "self-stretch bg-cover filter-[opacity(50%)] bg-[position:center_25%]";

/**
 * The AniList cover in its column: cropped near the top, fading in from the left.
 * In a narrow list the fade starts later, since the title extends into the column's start.
 * In the playlist it also fades out to the right, below the menu button next to its column.
 *
 * Both lists change where the title has about 285px next to the full cover.
 * "Up next" gets there earlier, without grip and menu and with a narrower cover:
 * in the one-column layouts at a viewport width of 480px, the playlist at 512px.
 */
export const ROW_COVER_CLASS = {
  playlist: `${COVER_CLASS} -mr-8 [mask-image:linear-gradient(to_right,transparent_45px,black_90px,black_calc(100%-3rem),transparent)] @lg:[mask-image:linear-gradient(to_right,transparent,black_60px,black_calc(100%-3rem),transparent)]`,
  upNext: `${COVER_CLASS} [mask-image:linear-gradient(to_right,transparent_40%,black_80%)] @min-[424px]:[mask-image:linear-gradient(to_right,transparent,black_40%)]`,
};

/** The columns of the text next to a cover, whose transparent start it takes in a narrow list. */
export const ROW_TEXT_BY_COVER_CLASS = {
  playlist: "-mr-11 @lg:mr-0",
  upNext: "-mr-11 @min-[424px]:mr-0",
};

/** The columns of the text without a cover, whose column it takes. */
export const ROW_TEXT_ALONE_CLASS = "col-span-2";

/** Why a playlist row's title is not shown in the default colour; `null` when it is. */
export type RowTitleState = "network" | "played" | null;

/**
 * The title colour state of a playlist row.
 * A network URL wins over a played row; a missing file only has its badge.
 */
export function rowTitleState(row: {
  network: boolean;
  played: boolean;
}): RowTitleState {
  if (row.network) return "network";
  if (row.played) return "played";
  return null;
}

/** The host of an `http` or `https` URL without a leading `www.`, else `null`. */
export function urlHost(source: string): string | null {
  if (!/^https?:\/\//i.test(source)) return null;
  try {
    return new URL(source).hostname.replace(/^www\./i, "");
  } catch {
    return null;
  }
}

/**
 * What a playlist row shows after the host: the channel of a video link,
 * else the subtitle or artist. Empty when that is only the host again.
 */
export function rowDetails(
  item: Pick<MediaItem, "source" | "videoLink" | "channel" | "subtitle" | "artist">,
): string {
  const details = item.videoLink ? item.channel : item.subtitle || item.artist;
  return details && details !== urlHost(item.source) ? details : "";
}

/**
 * How a playlist row uses its two text lines:
 * - `inline`: title, episode and badges on the first line, the subtitle on the second.
 * - `badges-below`: the badges move to the second line, before the subtitle.
 * - `wrapped`: the title takes both lines, around the episode at the end of the first
 *   and the badges at the end of the second.
 */
export type RowTextLayout = "inline" | "badges-below" | "wrapped";

/** The first layout that shows the whole title, else `wrapped`. Widths in px, 0 when absent. */
export function rowTextLayout(widths: {
  available: number;
  title: number;
  episode: number;
  badges: number;
  gap: number;
}): RowTextLayout {
  const { available, title, episode, badges, gap } = widths;
  const titleLine = title + (episode > 0 ? gap + episode : 0);
  if (titleLine > available) return "wrapped";
  if (badges > 0 && titleLine + gap + badges > available) return "badges-below";
  return "inline";
}
