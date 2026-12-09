import { displayFromAniparse, joinSubParts } from "./aniparse-display";
import { konkikaiApi } from "./api";
import { isNetworkMediaPath, isResolvableVideoUrl, mediaBasename } from "./format";
import { pathToMediaItem } from "./playlist-items";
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
/**
 * Sources to parse again although their rows look enriched, since the file name
 * rules changed; they keep that until a pass has a result for them.
 */
const forcedSources = new Set<string>();
/** A forced pass was requested while a batch was in flight, whose results predate it. */
let reparseAfterBatch = false;

type AniparseDisplay = { title: string | null; episodeLabel?: string; subtitle?: string };
/** `display: null` puts a forced row back to the regex display of its path. */
type AniparseUpdate = { forced: boolean; display: AniparseDisplay | null };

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

/** Look up better titles for the rows that still show their file name or a placeholder. */
export function enrichPlaylistTitles(store: PlayerStoreApi): void {
  const patchRows = rowPatcher(store);
  const items = store.getState().playlist;
  void resolvePlaylistTitles(items, patchRows);
  void enrichPlaylistWithAniparse(items, patchRows, () => store.getState().playlist);
}

/** Parse every local and direct media title again, after the file name rules changed. */
export function reparsePlaylistTitles(store: PlayerStoreApi): void {
  if (aniparseBatch) {
    reparseAfterBatch = true;
    return;
  }
  startForcedAniparse(rowPatcher(store), () => store.getState().playlist);
}

function startForcedAniparse(patchRows: RowPatcher, readPlaylist: () => MediaItem[]) {
  aniparseDone.clear();
  const items = readPlaylist();
  for (const item of items) {
    if (!isResolvableVideoUrl(item.source)) forcedSources.add(item.source);
  }
  void enrichPlaylistWithAniparse(items, patchRows, readPlaylist);
}

/** Parse `source` again the next time it is enriched, after it was edited or removed. */
export function forgetParsedTitle(source: string): void {
  aniparseDone.delete(source);
  forcedSources.delete(source);
}

function isEnriched(item: MediaItem, basename: string): boolean {
  if (forcedSources.has(item.source)) return false;
  return Boolean(item.title && item.title !== basename && item.episodeLabel);
}

function applyAniparseUpdate(row: MediaItem, update: AniparseUpdate): MediaItem | undefined {
  // A forced row starts from its path, so that nothing an old rule produced survives.
  const base = update.forced ? pathToMediaItem(row.source) : row;
  const d = update.display;
  const next: MediaItem = d
    ? {
        ...row,
        title: d.title ?? base.title,
        episodeLabel: d.episodeLabel ?? base.episodeLabel,
        subtitle: d.subtitle,
        artist: d.subtitle || base.artist || "",
      }
    : {
        ...row,
        title: base.title,
        episodeLabel: base.episodeLabel,
        subtitle: base.subtitle,
        artist: base.artist,
      };
  const unchanged =
    next.title === row.title
    && next.episodeLabel === row.episodeLabel
    && next.subtitle === row.subtitle
    && next.artist === row.artist;
  return unchanged ? undefined : next;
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
    type Pending = { key: string; basename: string; forced: boolean };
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
        forcedSources.delete(key);
        continue;
      }
      // Already enriched (series title + episode) — skip network.
      if (isEnriched(item, basename)) {
        aniparseDone.add(key);
        continue;
      }
      pending.push({ key, basename, forced: forcedSources.has(key) });
    }

    if (pending.length === 0) return;

    for (const p of pending) {
      aniparseInFlight.add(p.key);
      attempted.add(p.key);
    }

    const allUpdates = new Map<string, AniparseUpdate>();

    try {
      const CHUNK = 150;
      for (let i = 0; i < pending.length; i += CHUNK) {
        const chunk = pending.slice(i, i + CHUNK);
        const names = chunk.map((p) => p.basename);
        let batch: Awaited<ReturnType<typeof konkikaiApi.parseMediaBatch>>;
        try {
          batch = await konkikaiApi.parseMediaBatch(names);
        } catch {
          // Soft fail — leave keys out of aniparseDone so a later poll retries
          continue;
        }

        if (!batch.available) {
          aniparseDone.add("__unavailable__");
          // Keep the results of earlier chunks, and send forced rows not parsed yet
          // back to their path, rather than leave titles an old rule produced.
          for (const { key, forced } of pending.slice(i)) {
            if (!forced) continue;
            forcedSources.delete(key);
            allUpdates.set(key, { forced, display: null });
          }
          break;
        }

        const results = batch.results ?? {};
        for (const { key, basename, forced } of chunk) {
          // Done even without a usable parse, so the server is not asked every cycle.
          aniparseDone.add(key);
          forcedSources.delete(key);
          const entry = results[basename];
          const disp = entry
            ? displayFromAniparse(
                {
                  available: true,
                  parsed: entry.parsed,
                  confidence: entry.confidence,
                },
                basename,
              )
            : null;
          if (!disp || (!disp.title && !disp.episodeLabel && disp.subParts.length === 0)) {
            if (forced) allUpdates.set(key, { forced, display: null });
            continue;
          }
          allUpdates.set(key, {
            forced,
            display: {
              title: disp.title,
              episodeLabel: disp.episodeLabel,
              subtitle: joinSubParts(disp.subParts) || undefined,
            },
          });
        }
      }

      // Single store write for the whole enrichment pass.
      if (allUpdates.size > 0) {
        patchRows((row) => {
          const update = allUpdates.get(row.source);
          return update ? applyAniparseUpdate(row, update) : undefined;
        });
      }
    } finally {
      for (const p of pending) aniparseInFlight.delete(p.key);
    }
  })().finally(() => {
    aniparseBatch = null;
    if (reparseAfterBatch) {
      reparseAfterBatch = false;
      startForcedAniparse(patchRows, readPlaylist);
      return;
    }
    // A drop of several files queues one enrich per insert; only the first ran
    // while the batch lock was held. Drain anything still unparsed.
    const latest = readPlaylist();
    const still = latest.some((item) => {
      if (attempted.has(item.source)) return false;
      if (isResolvableVideoUrl(item.source)) return false;
      if (aniparseDone.has(item.source) || aniparseInFlight.has(item.source)) return false;
      const basename = mediaBasename(item.source);
      if (!basename) return false;
      return !isEnriched(item, basename);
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
