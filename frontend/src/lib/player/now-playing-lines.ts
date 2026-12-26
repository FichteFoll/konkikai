/**
 * The lines of the now-playing title block.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */
import { isNetworkMediaPath, mediaBasename } from "./format.ts";
import type { MediaItem } from "./types.ts";

/** The line below the title: the full file name of a local file, details such as the domain otherwise. */
export function nowPlayingDetail(item: MediaItem): string {
  if (!isNetworkMediaPath(item.source)) return mediaBasename(item.source);
  return [item.artist, item.year].filter(Boolean).join(" · ");
}

/**
 * The title, episode label and subtitle (kind and episode title) of the active track.
 * While mpv reports a media title, the active track carries that title and none of the others,
 * so they come from the current playlist item when it is the active track, as in the playlist.
 */
export function nowPlayingHeading(
  track: MediaItem,
  current: MediaItem | undefined,
): { title: string; episodeLabel?: string; subtitle?: string } {
  const item = current?.id === track.id ? current : track;
  return { title: item.title, episodeLabel: item.episodeLabel, subtitle: item.subtitle };
}
