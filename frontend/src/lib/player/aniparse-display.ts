import { formatEpisodeLabel, extractEpisode } from "./format.ts";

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
 * Append only for season ≥ 2. Season 1 is the default — no " S1" clutter.
 * Does not rewrite aniparse's series title string itself.
 */
function seasonSuffix(series: SeriesInfo): string {
  const seasons = series.season;
  if (!Array.isArray(seasons) || seasons.length === 0) return "";
  const n = seasons[0]?.number;
  if (typeof n !== "number" || !Number.isFinite(n) || n <= 1) return "";
  return ` S${n}`;
}

/**
 * aniparse splits "Pocket Monsters (2023)" into title and year,
 * but the year tells remakes apart and AniList names those entries the same way.
 */
function titleWithYear(seriesTitle: string, series: SeriesInfo): string {
  const year = series.year?.[0]?.number;
  if (typeof year !== "number" || !Number.isFinite(year)) return seriesTitle;
  return `${seriesTitle} (${year})`;
}

/** series title + " S2"+ when aniparse reports season ≥ 2 (skip if title already ends with S#). */
function titleWithSeason(seriesTitle: string, series: SeriesInfo): string {
  const suffix = seasonSuffix(series);
  if (!suffix) return seriesTitle;
  if (/\bS\d+\s*$/i.test(seriesTitle)) return seriesTitle;
  return `${seriesTitle}${suffix}`;
}

/**
 * Soft floor only. aniparse scores are not comparable across categories
 * (movies can outscore real TV eps); we mostly just drop near-zero noise.
 */
export function aniparseLooksReliable(
  payload: AniparsePayload | null | undefined,
): boolean {
  if (!payload?.available || !payload.parsed) return false;
  const conf =
    payload.confidence ?? (payload.parsed as { _confidence?: number })._confidence;
  if (typeof conf === "number" && conf < 0.45) return false;
  return true;
}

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
};

/**
 * Map aniparse dict → display fields.
 *
 * Phantom…06 → title "Phantom - Requiem for the Phantom", EP06, no sub
 * S02E34 - Telepathy → title "?", EP34, sub "Telepathy"
 *   (no series title → do NOT promote episode title to the main line)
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

  // Nothing useful
  if (!seriesTitle && !episodeTitle && !episodeLabel) return null;

  const subParts: string[] = [];

  if (seriesTitle) {
    // Series known → main is series (+ season when present); episode stays grey EP##
    const main = titleWithSeason(titleWithYear(seriesTitle, series!), series!);
    if (episodeTitle && episodeTitle !== seriesTitle && episodeTitle !== main) {
      subParts.push(episodeTitle);
    }
    return {
      title: main,
      episodeLabel,
      subParts,
    };
  }

  // No series title: never invent one from the episode title.
  // "?" + EP## is honest; episode title belongs on the second line.
  if (episodeTitle) subParts.push(episodeTitle);
  return {
    title: episodeLabel ? "?" : null,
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
  // Episode only on the second line — do not surface parsed years as subtitles.
  return {
    title: null,
    episodeLabel,
    subParts: [],
  };
}
