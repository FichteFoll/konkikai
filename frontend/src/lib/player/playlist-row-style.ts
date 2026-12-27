/** Why a playlist row's title is not shown in the default colour; `null` when it is. */
export type RowTitleState = "missing" | "network" | "played" | null;

/**
 * The title colour state of a playlist row.
 * A missing file wins over a network URL, which wins over a played row.
 */
export function rowTitleState(row: {
  missing: boolean;
  network: boolean;
  played: boolean;
}): RowTitleState {
  if (row.missing) return "missing";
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
