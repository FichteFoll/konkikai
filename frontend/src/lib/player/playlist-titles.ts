import { konkikaiApi } from "./api";
import { isResolvableVideoUrl } from "./format";
import type { PlayerStoreApi } from "./store";
import type { MediaItem } from "./types";

/** Replaces each playlist row for which `patch` returns a new row, in one store write. */
type RowPatcher = (patch: (row: MediaItem) => MediaItem | undefined) => void;

/** Failed resolve attempts — do not retry until process reload. */
const failedTitleKeys = new Set<string>();
const inFlightTitleKeys = new Set<string>();
let titleResolveInFlight: Promise<void> | null = null;

function titleResolveKey(source: string) {
  return source.trim();
}

function isPlaceholderTitle(title: string) {
  return /^(YouTube|Vimeo|X|Reddit) video$/i.test(title);
}

function rowPatcher(store: PlayerStoreApi): RowPatcher {
  return (patch) => {
    store.setState((s) => {
      let any = false;
      const playlist = s.playlist.map((row) => {
        const next = patch(row);
        if (!next) return row;
        any = true;
        return next;
      });
      return any ? { playlist } : s;
    });
  };
}

/** Look up the titles of the video platform URLs that still show a placeholder. */
export function enrichPlaylistTitles(store: PlayerStoreApi): void {
  void resolvePlaylistTitles(store.getState().playlist, rowPatcher(store));
}

/** Resolve allowlisted http(s) titles once via Flask → yt-dlp -J. */
async function resolvePlaylistTitles(items: MediaItem[], patchRows: RowPatcher) {
  if (titleResolveInFlight) return titleResolveInFlight;

  titleResolveInFlight = (async () => {
    const pending = items.filter((item) => {
      if (!isResolvableVideoUrl(item.source)) return false;
      const key = titleResolveKey(item.source);
      if (failedTitleKeys.has(key) || inFlightTitleKeys.has(key)) return false;
      return isPlaceholderTitle(item.title);
    });
    if (pending.length === 0) return;

    for (const item of pending) inFlightTitleKeys.add(titleResolveKey(item.source));

    // Parallel resolve (yt-dlp is server-side; a small pool is enough).
    const CONCURRENCY = 4;
    const titles = new Map<string, string>();
    let cursor = 0;

    async function worker() {
      while (cursor < pending.length) {
        const item = pending[cursor++]!;
        const key = titleResolveKey(item.source);
        try {
          const res = await konkikaiApi.resolveTitle(item.source);
          if (res.title) titles.set(key, res.title);
          else failedTitleKeys.add(key);
        } catch {
          failedTitleKeys.add(key);
        } finally {
          inFlightTitleKeys.delete(key);
        }
      }
    }

    const pool = Array.from({ length: Math.min(CONCURRENCY, pending.length) }, () => worker());
    await Promise.all(pool);

    if (titles.size === 0) return;

    patchRows((row) => {
      const t = titles.get(titleResolveKey(row.source));
      return t ? { ...row, title: t } : undefined;
    });
  })().finally(() => {
    titleResolveInFlight = null;
  });

  return titleResolveInFlight;
}
