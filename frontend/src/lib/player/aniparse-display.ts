import type { ParseDisplay } from "./api.ts";
import { formatEpisodeLabel } from "./format.ts";

export type DisplayFields = {
  /**
   * Main line:
   * - series title if present
   * - "?" when we only know the episode # or kind (honest, no fake series)
   * - null → caller keeps basename
   */
  title: string | null;
  /** EP06 — rendered beside the title, always visible when known */
  episodeLabel?: string;
  /**
   * Second line: the kind (NCOP, SP 1, OVA) and the episode title when
   * available (never the series title).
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
  const title = display.title ?? null;
  const episode = display.episode ?? null;
  const episodeTitle = display.episodeTitle ?? null;
  const year = display.year ?? null;
  const kind = display.kind ?? null;
  return {
    title: title ?? (episode !== null || kind ? "?" : null),
    episodeLabel: episode !== null ? formatEpisodeLabel(episode) : undefined,
    subParts: [kind, episodeTitle].filter((part): part is string => !!part),
    year: year !== null ? String(year) : undefined,
  };
}

export function joinSubParts(parts: string[]): string {
  return parts.filter(Boolean).join(", ");
}
