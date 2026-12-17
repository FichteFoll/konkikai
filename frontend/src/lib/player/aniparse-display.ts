import type { ParseDisplay } from "./api.ts";
import { formatEpisodeLabel, extractEpisode } from "./format.ts";

export type DisplayFields = {
  /**
   * Main line:
   * - series title if present
   * - "?" when we only know episode # / episode title (honest — no fake series)
   * - null → caller keeps basename
   */
  title: string | null;
  /** EP06 — rendered beside the title, always visible when known */
  episodeLabel?: string;
  /**
   * Second line: episode title when available (never the series title).
   */
  subParts: string[];
  /** Year of the series, as the backend read it. */
  year?: string;
};

/**
 * Map the backend's display fields of a file name to a playlist row.
 *
 * S02E34 - Telepathy → title "?", EP34, sub "Telepathy"
 *   (no series title → do NOT promote episode title to the main line)
 */
export function displayFromBackend(
  display: ParseDisplay | null | undefined,
): DisplayFields | null {
  if (!display) return null;
  const { title, episode, episodeTitle, year } = display;
  return {
    title: title ?? (episode !== null ? "?" : null),
    episodeLabel: episode !== null ? formatEpisodeLabel(episode) : undefined,
    subParts: episodeTitle ? [episodeTitle] : [],
    year: year !== null ? String(year) : undefined,
  };
}

export function joinSubParts(parts: string[]): string {
  return parts.filter(Boolean).join(", ");
}

/** Local regex fallback until the backend has read the name, or when aniparse is unavailable. */
export function displayFromRegex(basename: string): DisplayFields {
  const episodeLabel = extractEpisode(basename);
  // Episode only on the second line — do not surface parsed years as subtitles.
  return {
    title: null,
    episodeLabel,
    subParts: [],
  };
}
