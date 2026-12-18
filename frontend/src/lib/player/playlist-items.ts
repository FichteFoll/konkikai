import { displayFromBackend, joinSubParts } from "./aniparse-display.ts";
import type { ParseDisplay } from "./api.ts";
import { mediaBasename, parseMediaInput } from "./format.ts";
import type { MediaItem } from "./types.ts";

const AUDIO_EXT_RE = /\.(mp3|flac|m4a|aac|ogg|opus|wav)(\?|$)/i;
/** Soft cap so long-running sessions cannot grow the cache without bound. */
const PATH_ITEM_CACHE_MAX = 500;
const pathItemCache = new Map<string, MediaItem>();

export function pathToMediaItem(path: string): MediaItem {
  const cached = pathItemCache.get(path);
  if (cached) return cached;

  const parsed = parseMediaInput(path);
  const base = mediaBasename(path);
  const audio = AUDIO_EXT_RE.test(base) || AUDIO_EXT_RE.test(path);
  // The episode and year come from the backend's reading of the name,
  // so until it answers a row shows its bare file name.
  // Platform URLs (YouTube…) keep parseMediaInput's title and subtitle.
  const title = parsed.title || base || path;
  const subtitle = parsed.isUrl ? parsed.subtitle : undefined;
  const item: MediaItem = {
    id: path,
    title,
    artist: subtitle || "",
    duration: 0,
    source: path,
    kind: audio ? "audio" : "video",
    subtitle,
  };
  if (pathItemCache.size >= PATH_ITEM_CACHE_MAX) {
    // Map keeps insertion order — drop oldest entry.
    const oldest = pathItemCache.keys().next().value;
    if (oldest != null) pathItemCache.delete(oldest);
  }
  pathItemCache.set(path, item);
  return item;
}

/**
 * Rebuild playlist rows from the Syncplay paths and the display fields the backend sent,
 * reusing previous MediaItem objects whenever nothing about them changed.
 * A path without a key in `displays` keeps its previous row (and its yt-dlp title),
 * so only brand-new paths pay for parseMediaInput.
 */
export function playlistFromPayload(
  paths: string[],
  displays: Record<string, ParseDisplay | null> | undefined,
  prev: MediaItem[],
): MediaItem[] {
  const prevBySource = new Map<string, MediaItem>();
  for (const item of prev) prevBySource.set(item.source, item);
  const next = paths.map((path) => {
    const row = prevBySource.get(path) ?? pathToMediaItem(path);
    if (!displays || !Object.hasOwn(displays, path)) return row;
    return withDisplay(row, displays[path] ?? null);
  });
  const unchanged = next.length === prev.length && next.every((row, i) => row === prev[i]);
  return unchanged ? prev : next;
}

/**
 * Apply the backend's display fields of a row's file name.
 * The bare row of its path is the base, so that nothing an older reading produced survives;
 * `null` puts the row back to its bare file name.
 */
function withDisplay(row: MediaItem, display: ParseDisplay | null): MediaItem {
  const base = pathToMediaItem(row.source);
  const d = displayFromBackend(display);
  let fields: Pick<MediaItem, "title" | "episodeLabel" | "subtitle" | "artist" | "year">;
  if (d) {
    const subtitle = joinSubParts(d.subParts) || undefined;
    fields = {
      title: d.title ?? base.title,
      episodeLabel: d.episodeLabel,
      subtitle,
      artist: subtitle || base.artist || "",
      year: d.year,
    };
  } else {
    fields = {
      title: base.title,
      episodeLabel: base.episodeLabel,
      subtitle: base.subtitle,
      artist: base.artist,
      year: base.year,
    };
  }
  const unchanged =
    fields.title === row.title
    && fields.episodeLabel === row.episodeLabel
    && fields.subtitle === row.subtitle
    && fields.artist === row.artist
    && fields.year === row.year;
  return unchanged ? row : { ...row, ...fields };
}

/**
 * Preserve yt-dlp titles and display fields when a caller still builds rows via
 * pathToMediaItem (add/update). Prefer playlistFromPayload for full rebuilds.
 */
export function mergeResolvedTitles(next: MediaItem[], prev: MediaItem[]): MediaItem[] {
  if (prev.length === 0) return next;
  const prevBySource = new Map(prev.map((i) => [i.source, i]));
  let changed = false;
  const out = next.map((item) => {
    const was = prevBySource.get(item.source);
    if (!was) return item;
    const basename = mediaBasename(item.source);
    let title = item.title;
    let episodeLabel = item.episodeLabel;
    let year = item.year;
    let subtitle = item.subtitle;
    let artist = item.artist;
    if (was.title && was.title !== basename) title = was.title;
    if (was.episodeLabel) episodeLabel = was.episodeLabel;
    if (was.year) year = was.year;
    if (was.subtitle) {
      subtitle = was.subtitle;
      artist = was.subtitle;
    }
    if (
      title === item.title &&
      episodeLabel === item.episodeLabel &&
      year === item.year &&
      subtitle === item.subtitle &&
      artist === item.artist
    ) {
      // Prefer the previous object identity when nothing changed.
      return was.source === item.source && was.title === title ? was : item;
    }
    changed = true;
    return { ...item, title, episodeLabel, year, subtitle, artist };
  });
  return changed ? out : next;
}

/** Rows for `paths`, keeping the resolved titles of rows in `prev`. */
export function rowsForPaths(paths: string[], prev: MediaItem[]): MediaItem[] {
  return mergeResolvedTitles(paths.map(pathToMediaItem), prev);
}
