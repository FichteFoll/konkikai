import { formatEpisodeLabel, extractEpisode, extractYear, formatFileMetaLine } from "./format";

export type AniparsePayload = {
  available: boolean;
  name?: string;
  parsed?: Record<string, unknown> | null;
  confidence?: number | null;
  error?: string;
};

type EpisodeInfo = {
  number?: number;
  title?: string;
  release_version?: string | number;
};

type SeriesInfo = {
  title?: string;
  episode?: EpisodeInfo[];
  year?: { number?: number }[];
  season?: { number?: number }[];
};

function firstSeries(parsed: Record<string, unknown>): SeriesInfo | null {
  const series = parsed.series;
  if (!Array.isArray(series) || series.length === 0) return null;
  const s = series[0];
  if (!s || typeof s !== "object") return null;
  return s as SeriesInfo;
}

function firstEpisode(series: SeriesInfo): EpisodeInfo | null {
  const eps = series.episode;
  if (!Array.isArray(eps) || eps.length === 0) return null;
  const e = eps[0];
  return e && typeof e === "object" ? e : null;
}

/**
 * Soft floor only. aniparse scores are not comparable across categories
 * (movies can outscore real TV eps); we mostly just drop near-zero noise.
 * Values may exceed 1.0 — do NOT scale by /100.
 */
export function aniparseLooksReliable(
  payload: AniparsePayload | null | undefined,
): boolean {
  if (!payload?.available || !payload.parsed) return false;
  const conf = payload.confidence ?? (payload.parsed as { _confidence?: number })._confidence;
  if (typeof conf === "number" && conf < 0.45) return false;
  return true;
}

export type DisplayFields = {
  /**
   * Main line:
   * - series title if present
   * - else episode title if present
   * - else null → caller keeps basename
   */
  title: string | null;
  /** EP06 — rendered beside the title, always visible */
  episodeLabel?: string;
  /**
   * Second line: episode title only (when series title is the main line).
   * No language / group / year clutter — those stay in Edit path.
   * URL host, if any, is applied by the caller and still wins.
   */
  subParts: string[];
};

/**
 * Map aniparse dict → display fields.
 *
 * Phantom…06 → title "Phantom - Requiem for the Phantom", episodeLabel EP06
 * S02E35 - Life Is… → title "Life Is an Unknown Course", episodeLabel EP35
 *   (no series title → episode title becomes the main title)
 */
export function displayFromAniparse(
  payload: AniparsePayload,
  _fallbackBasename: string,
): DisplayFields | null {
  if (!aniparseLooksReliable(payload) || !payload.parsed) return null;

  const series = firstSeries(payload.parsed);
  const ep = series ? firstEpisode(series) : null;
  const seriesTitle = series?.title?.trim() || "";
  const episodeTitle = ep?.title?.trim() || "";

  const episodeLabel =
    typeof ep?.number === "number" && Number.isFinite(ep.number)
      ? formatEpisodeLabel(ep.number)
      : undefined;

  // Need at least a series title, or an episode title to promote
  if (!seriesTitle && !episodeTitle) return null;

  // Main title: series if present, otherwise promote episode title
  const title = seriesTitle || episodeTitle || null;

  // Episode title as sub only when the main line is the series (not already the title)
  const subParts: string[] = [];
  if (seriesTitle && episodeTitle && episodeTitle !== seriesTitle) {
    subParts.push(episodeTitle);
  }

  return {
    title,
    episodeLabel,
    subParts,
  };
}

export function joinSubParts(parts: string[]): string {
  return parts.filter(Boolean).join(", ");
}

/** Local regex fallback when aniparse unavailable or untrusted. */
export function displayFromRegex(basename: string): DisplayFields {
  const episodeLabel = extractEpisode(basename);
  const year = extractYear(basename);
  // Year only on sub for regex path; episode is EP## beside title
  const sub = year ? [year] : [];
  return {
    title: null, // keep full basename as title
    episodeLabel,
    subParts: sub,
  };
}
