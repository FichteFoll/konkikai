import { displayFromAniparse, joinSubParts } from "./aniparse-display";
import { playerctlApi } from "./api";
import { isNetworkMediaPath, isResolvableVideoUrl, mediaBasename } from "./format";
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

const aniparseDone = new Set<string>();
const aniparseInFlight = new Set<string>();
let aniparseBatch: Promise<void> | null = null;

/** Look up better titles for the rows that still show their file name or a placeholder. */
export function enrichPlaylistTitles(store: PlayerStoreApi): void {
  const patchRows: RowPatcher = (patch) => {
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
  const items = store.getState().playlist;
  void resolvePlaylistTitles(items, patchRows);
  void enrichPlaylistWithAniparse(items, patchRows, () => store.getState().playlist);
}

/** Parse `source` again the next time it is enriched, after it was edited or removed. */
export function forgetParsedTitle(source: string): void {
  aniparseDone.delete(source);
}

/** Parse local and direct media file names once via Flask → aniparse. */
async function enrichPlaylistWithAniparse(
  items: MediaItem[],
  patchRows: RowPatcher,
  readPlaylist: () => MediaItem[],
) {
  if (aniparseDone.has("__unavailable__")) return;
  if (aniparseBatch) return aniparseBatch;
  // Rows this batch sent; a failed request leaves them retryable by a later poll,
  // but the drain below must not retry them at once, or a down server loops.
  const attempted = new Set<string>();
  aniparseBatch = (async () => {
    type Pending = { key: string; basename: string };
    const pending: Pending[] = [];

    for (const item of items) {
      // yt-dlp platforms only — direct media URLs still get basename aniparse.
      if (isResolvableVideoUrl(item.source)) continue;
      const key = item.source;
      if (aniparseDone.has(key) || aniparseInFlight.has(key)) continue;

      const basename = mediaBasename(key);
      if (!basename || (basename === key && isNetworkMediaPath(key))) {
        // Could not extract a filename from a network path — skip.
        aniparseDone.add(key);
        continue;
      }
      // Already enriched (series title + episode) — skip network.
      if (item.title && item.title !== basename && item.episodeLabel) {
        aniparseDone.add(key);
        continue;
      }
      pending.push({ key, basename });
    }

    if (pending.length === 0) return;

    for (const p of pending) {
      aniparseInFlight.add(p.key);
      attempted.add(p.key);
    }

    const allUpdates = new Map<
      string,
      { title: string | null; episodeLabel?: string; subtitle?: string }
    >();

    try {
      const CHUNK = 150;
      for (let i = 0; i < pending.length; i += CHUNK) {
        const chunk = pending.slice(i, i + CHUNK);
        const names = chunk.map((p) => p.basename);
        let batch: Awaited<ReturnType<typeof playerctlApi.parseMediaBatch>>;
        try {
          batch = await playerctlApi.parseMediaBatch(names);
        } catch {
          // Soft fail — leave keys out of aniparseDone so a later poll retries
          continue;
        }

        if (!batch.available) {
          aniparseDone.add("__unavailable__");
          return;
        }

        const results = batch.results ?? {};
        for (const { key, basename } of chunk) {
          const entry = results[basename];
          if (!entry) {
            // No parse for this name — do not hammer the server every cycle.
            aniparseDone.add(key);
            continue;
          }
          const disp = displayFromAniparse(
            {
              available: true,
              parsed: entry.parsed,
              confidence: entry.confidence,
            },
            basename,
          );
          aniparseDone.add(key);
          if (!disp) continue;
          if (!disp.title && !disp.episodeLabel && disp.subParts.length === 0) {
            continue;
          }
          allUpdates.set(key, {
            title: disp.title,
            episodeLabel: disp.episodeLabel,
            subtitle: joinSubParts(disp.subParts) || undefined,
          });
        }
      }

      // Single store write for the whole enrichment pass.
      if (allUpdates.size > 0) {
        patchRows((row) => {
          const u = allUpdates.get(row.source);
          if (!u) return undefined;
          return {
            ...row,
            title: u.title != null ? u.title : row.title,
            episodeLabel: u.episodeLabel ?? row.episodeLabel,
            subtitle: u.subtitle,
            artist: u.subtitle || row.artist || "",
          };
        });
      }
    } finally {
      for (const p of pending) aniparseInFlight.delete(p.key);
    }
  })().finally(() => {
    aniparseBatch = null;
    // A drop of several files queues one enrich per insert; only the first ran
    // while the batch lock was held. Drain anything still unparsed.
    const latest = readPlaylist();
    const still = latest.some((item) => {
      if (attempted.has(item.source)) return false;
      if (isResolvableVideoUrl(item.source)) return false;
      if (aniparseDone.has(item.source) || aniparseInFlight.has(item.source)) return false;
      const basename = mediaBasename(item.source);
      if (!basename) return false;
      if (item.title && item.title !== basename && item.episodeLabel) return false;
      return true;
    });
    if (still) void enrichPlaylistWithAniparse(latest, patchRows, readPlaylist);
  });
  return aniparseBatch;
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
          const res = await playerctlApi.resolveTitle(item.source);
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
