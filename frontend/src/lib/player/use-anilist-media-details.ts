import { useEffect, useState } from "react";
import { konkikaiApi, type AnilistMediaDetails } from "@/lib/player/api";

/** Upper bound of an entry's lifetime, as in the backend's details cache. */
const DETAILS_TTL_MS = 6 * 3600 * 1000;

/** Lower bound of an entry's lifetime, so that a past airing time does not refetch in a loop. */
const DETAILS_MIN_TTL_MS = 60 * 1000;

const RETRY_MIN_S = 5;
const RETRY_MAX_S = 120;

type CacheEntry = { details: AnilistMediaDetails; fetchedAt: number };

/** Loaded details by media id, so that switching tabs or items does not refetch. */
const cache = new Map<number, CacheEntry>();

/** The backend's `cache_ttl` rule: 6 h, but not past the next episode's airing, and at least 60 s. */
function expiresAt({ details, fetchedAt }: CacheEntry): number {
  let ttl = DETAILS_TTL_MS;
  if (details.nextAiring) ttl = Math.min(ttl, details.nextAiring.airingAt * 1000 - fetchedAt);
  return fetchedAt + Math.max(ttl, DETAILS_MIN_TTL_MS);
}

export type AnilistMediaDetailsFailure = { rateLimited: boolean };

type Loaded = {
  mediaId: number;
  details: AnilistMediaDetails | null;
  failure: AnilistMediaDetailsFailure | null;
};

/**
 * AniList details of `mediaId` from the backend.
 * An expired entry stays shown while it is refetched;
 * failures are retried with a doubling delay while mounted.
 */
export function useAnilistMediaDetails(mediaId: number | undefined): {
  details: AnilistMediaDetails | null;
  failure: AnilistMediaDetailsFailure | null;
} {
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    if (mediaId === undefined) return;
    const id = mediaId;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;

    const refreshWhenExpired = (entry: CacheEntry) => {
      timer = setTimeout(load, expiresAt(entry) - Date.now());
    };

    const fail = (failure: AnilistMediaDetailsFailure, rateLimitedFor?: number) => {
      setLoaded({ mediaId: id, details: cache.get(id)?.details ?? null, failure });
      const backoff = Math.min(RETRY_MAX_S, RETRY_MIN_S * 2 ** attempt++);
      timer = setTimeout(load, Math.max(rateLimitedFor ?? 0, backoff) * 1000);
    };

    async function load() {
      const cached = cache.get(id);
      if (cached && expiresAt(cached) > Date.now()) {
        refreshWhenExpired(cached);
        return;
      }
      try {
        const res = await konkikaiApi.anilistMediaDetails(id);
        if (cancelled) return;
        if (!res.ok) {
          fail({ rateLimited: res.rateLimited ?? res.error === "rate_limited" }, res.rateLimitedFor);
          return;
        }
        attempt = 0;
        const entry = { details: res.media, fetchedAt: Date.now() };
        cache.set(id, entry);
        setLoaded({ mediaId: id, details: res.media, failure: null });
        refreshWhenExpired(entry);
      } catch {
        if (cancelled) return;
        fail({ rateLimited: false });
      }
    }

    void load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [mediaId]);

  if (mediaId === undefined) return { details: null, failure: null };
  if (loaded?.mediaId === mediaId) return { details: loaded.details, failure: loaded.failure };
  return { details: cache.get(mediaId)?.details ?? null, failure: null };
}
