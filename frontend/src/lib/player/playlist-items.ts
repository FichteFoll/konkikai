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
  // The episode, the year and the titles of video links come from the backend,
  // so until it answers a row shows its bare file name, or the last path segment or host of a URL.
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
 * A path without a key in `displays` keeps its previous row,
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

type DisplayedFields = Pick<
  MediaItem,
  | "title"
  | "episodeLabel"
  | "subtitle"
  | "artist"
  | "year"
  | "fileName"
  | "videoLink"
  | "titleResolved"
  | "channel"
>;

/**
 * Apply the backend's display fields of a row's entry.
 * The bare row of its path is the base, so that nothing an older reading produced survives;
 * `null` puts the row back to its bare file name.
 */
function withDisplay(row: MediaItem, display: ParseDisplay | null): MediaItem {
  const fields = displayedFields(pathToMediaItem(row.source), display);
  const unchanged = (Object.keys(fields) as (keyof DisplayedFields)[]).every(
    (key) => fields[key] === row[key],
  );
  return unchanged ? row : { ...row, ...fields };
}

/** Every field a display decides, with `undefined` for those it leaves empty. */
function displayedFields(base: MediaItem, display: ParseDisplay | null): DisplayedFields {
  const d = displayFromBackend(display);
  const channel = display?.channel ?? undefined;
  let subtitle = base.subtitle;
  if (display?.videoLink) subtitle = [base.subtitle, channel].filter(Boolean).join(" · ");
  else if (d) subtitle = joinSubParts(d.subParts);
  return {
    title: d?.title ?? base.title,
    episodeLabel: d?.episodeLabel,
    subtitle: subtitle || undefined,
    artist: subtitle || base.artist,
    year: d?.year,
    fileName: display?.fileName,
    videoLink: display?.videoLink,
    titleResolved: display?.titleResolved,
    channel,
  };
}

/**
 * Preserve the display fields when a caller still builds rows via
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
    const fileName = was.fileName ?? item.fileName;
    let { videoLink, titleResolved, channel } = item;
    if (was.title && was.title !== basename) title = was.title;
    if (was.episodeLabel) episodeLabel = was.episodeLabel;
    if (was.year) year = was.year;
    if (was.subtitle) {
      subtitle = was.subtitle;
      artist = was.subtitle;
    }
    if (was.videoLink) ({ videoLink, titleResolved, channel } = was);
    if (
      title === item.title &&
      episodeLabel === item.episodeLabel &&
      year === item.year &&
      subtitle === item.subtitle &&
      artist === item.artist &&
      fileName === item.fileName &&
      videoLink === item.videoLink &&
      titleResolved === item.titleResolved &&
      channel === item.channel
    ) {
      // Prefer the previous object identity when nothing changed.
      return was.source === item.source && was.title === title ? was : item;
    }
    changed = true;
    return {
      ...item,
      title,
      episodeLabel,
      year,
      subtitle,
      artist,
      fileName,
      videoLink,
      titleResolved,
      channel,
    };
  });
  return changed ? out : next;
}

/** Rows for `paths`, keeping the display fields of rows in `prev`. */
export function rowsForPaths(paths: string[], prev: MediaItem[]): MediaItem[] {
  return mergeResolvedTitles(paths.map(pathToMediaItem), prev);
}
