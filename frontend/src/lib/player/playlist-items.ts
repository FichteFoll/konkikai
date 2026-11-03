import { displayFromRegex, joinSubParts } from "./aniparse-display.ts";
import { isResolvableVideoUrl, mediaBasename, parseMediaInput } from "./format.ts";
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
  // Platform URLs (YouTube…): keep parseMediaInput title — never aniparse.
  // Local paths and direct media URLs: regex on basename only.
  let title = parsed.title || base || path;
  let subtitle = parsed.subtitle;
  let episodeLabel: string | undefined;
  if (!isResolvableVideoUrl(path)) {
    const local = displayFromRegex(base);
    if (local.title) title = local.title;
    episodeLabel = local.episodeLabel;
    const regexSub = joinSubParts(local.subParts) || undefined;
    subtitle = parsed.isUrl ? parsed.subtitle || regexSub : regexSub;
  }
  const item: MediaItem = {
    id: path,
    title,
    artist: subtitle || "",
    duration: 0,
    source: path,
    kind: audio ? "audio" : "video",
    year: parsed.year,
    episodeLabel,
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
 * Rebuild playlist rows from Syncplay paths, reusing previous MediaItem
 * objects (and their aniparse / yt-dlp titles) whenever the path is unchanged.
 * Only brand-new paths pay for parseMediaInput / regex.
 */
export function playlistFromPaths(paths: string[], prev: MediaItem[]): MediaItem[] {
  if (paths.length === 0) return [];
  const prevBySource = new Map<string, MediaItem>();
  for (const item of prev) prevBySource.set(item.source, item);
  return paths.map((p) => prevBySource.get(p) ?? pathToMediaItem(p));
}

/**
 * Preserve yt-dlp / aniparse titles when a caller still builds rows via
 * pathToMediaItem (add/update). Prefer playlistFromPaths for full rebuilds.
 */
export function mergeResolvedTitles(
  next: MediaItem[],
  prev: MediaItem[],
): MediaItem[] {
  if (prev.length === 0) return next;
  const prevBySource = new Map(prev.map((i) => [i.source, i]));
  let changed = false;
  const out = next.map((item) => {
    const was = prevBySource.get(item.source);
    if (!was) return item;
    const basename = mediaBasename(item.source);
    let title = item.title;
    let episodeLabel = item.episodeLabel;
    let subtitle = item.subtitle;
    let artist = item.artist;
    if (was.title && was.title !== basename) title = was.title;
    if (was.episodeLabel) episodeLabel = was.episodeLabel;
    if (was.subtitle) {
      subtitle = was.subtitle;
      artist = was.subtitle;
    }
    if (
      title === item.title &&
      episodeLabel === item.episodeLabel &&
      subtitle === item.subtitle &&
      artist === item.artist
    ) {
      // Prefer the previous object identity when nothing changed.
      return was.source === item.source && was.title === title ? was : item;
    }
    changed = true;
    return { ...item, title, episodeLabel, subtitle, artist };
  });
  return changed ? out : next;
}

/** Rows for `paths`, keeping the resolved titles of rows in `prev`. */
export function rowsForPaths(paths: string[], prev: MediaItem[]): MediaItem[] {
  return mergeResolvedTitles(paths.map(pathToMediaItem), prev);
}
