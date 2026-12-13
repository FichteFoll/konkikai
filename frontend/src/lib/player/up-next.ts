import { isPlaylistSeparator, parsePlaylistMarker } from "./playlist-markers.ts";

export const UP_NEXT_LIMIT = 10;

/** Why automatic playback stops after the last listed item. */
export type UpNextEnd =
  | { kind: "separator" }
  | { kind: "section"; name: string }
  | { kind: "sectionEnd"; name: string }
  | { kind: "playlistEnd" }
  /** The last listed item is a URL on an untrusted domain, which is not advanced to. */
  | { kind: "untrusted" };

/** `null` when there is no valid current index. */
export type UpNext = { indices: number[]; more: number; end: UpNextEnd } | null;

/**
 * The items after `current` that play automatically one after another,
 * mirroring the backend's EOF advance (`_advance_after_eof`):
 * it stops at the end of the playlist, before any marker line,
 * and before a URL on an untrusted domain, which is still listed here.
 * `indices` holds the first `limit` of them, `more` counts the rest.
 */
export function upNext(
  paths: readonly string[],
  current: number,
  isUntrusted: (path: string) => boolean,
  limit = UP_NEXT_LIMIT,
): UpNext {
  if (current < 0 || current >= paths.length) return null;
  const listed: number[] = [];
  let end: UpNextEnd = { kind: "playlistEnd" };
  for (let index = current + 1; index < paths.length; index++) {
    const path = paths[index]!;
    if (isPlaylistSeparator(path)) {
      end = parsePlaylistMarker(path) ?? { kind: "separator" };
      break;
    }
    listed.push(index);
    if (isUntrusted(path)) {
      end = { kind: "untrusted" };
      break;
    }
  }
  return {
    indices: listed.slice(0, limit),
    more: Math.max(0, listed.length - limit),
    end,
  };
}
