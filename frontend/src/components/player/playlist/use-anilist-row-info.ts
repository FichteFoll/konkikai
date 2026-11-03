import { useEffect, useRef, useState } from "react";
import { playerctlApi } from "@/lib/player/api";
import { episodeNumberFromLabel } from "@/lib/player/anilist-tones";
import type { MediaItem } from "@/lib/player/types";
import { seriesTitleForAnilist } from "@/lib/player/use-anilist-sync";

/** Upper bound of the doubling delay between lookups of deferred AniList titles. */
const ANILIST_RETRY_MAX_S = 120;

/** AniList match (server-side, cached there) + list status (logged in only) of a row. */
export type AnilistRowInfo = {
  mediaId?: number;
  coverImage?: string;
  matched: boolean;
  inList?: boolean;
  progress?: number | null;
  status?: string | null;
  /** Episode after anime-relations (continuous → cour-local). */
  effectiveEpisode?: number;
};

/**
 * AniList info of the playlist rows by source: covers for every match,
 * list progress and status for color hints when logged in.
 */
export function useAnilistRowInfo(items: MediaItem[], anilistLoggedIn: boolean) {
  const [anilistInfo, setAnilistInfo] = useState<Record<string, AnilistRowInfo>>({});
  /** Bumped when user flushes AniList list cache from settings. */
  const [anilistRefreshTick, setAnilistRefreshTick] = useState(0);
  const anilistForceFreshRef = useRef(false);
  /** Bumped to look up titles the backend deferred (rate limit, AniList down). */
  const [anilistRetryTick, setAnilistRetryTick] = useState(0);
  const anilistRetryAttemptRef = useRef(0);
  /** Titles the last lookup deferred; a retry run asks only for these. */
  const anilistDeferredRef = useRef<Set<string>>(new Set());
  const anilistRetryOnlyRef = useRef(false);
  useEffect(() => {
    const onFlush = () => {
      anilistForceFreshRef.current = true;
      setAnilistInfo({});
      setAnilistRefreshTick((n) => n + 1);
    };
    window.addEventListener("pctl-anilist-cache-flushed", onFlush);
    return () => window.removeEventListener("pctl-anilist-cache-flushed", onFlush);
  }, []);

  // Match titles → covers; when logged in also MediaList progress/status for color hints.
  // Covers are shown as soon as the match answers; titles the backend deferred
  // are retried on their own, without asking again for the ones it answered.
  useEffect(() => {
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    const scheduleRetry = (retryAfter: number | null | undefined, progressed: boolean) => {
      if (retryAfter == null) {
        anilistRetryAttemptRef.current = 0;
        return;
      }
      if (progressed) anilistRetryAttemptRef.current = 0;
      const attempt = anilistRetryAttemptRef.current++;
      const backoff = Math.min(ANILIST_RETRY_MAX_S, 2 ** attempt * 2);
      const delay = Math.max(retryAfter, backoff) * 1000;
      retryTimer = setTimeout(() => {
        anilistRetryOnlyRef.current = true;
        setAnilistRetryTick((n) => n + 1);
      }, delay);
    };
    const run = async () => {
      const retryOnly = anilistRetryOnlyRef.current;
      anilistRetryOnlyRef.current = false;
      const pending = items.filter((it) => !/^\s*-{10,}/.test(it.source));
      const titleBySource = new Map<string, string>();
      for (const it of pending) {
        const title = seriesTitleForAnilist(it);
        if (!title || title.length < 2) continue;
        if (retryOnly && !anilistDeferredRef.current.has(title)) continue;
        titleBySource.set(it.source, title);
      }
      if (titleBySource.size === 0) return;

      const next: Record<string, AnilistRowInfo> = {};
      let retryAfter: number | null | undefined;
      let withStatus = false;
      try {
        const batch = await playerctlApi.anilistMatchBatch([
          ...new Set(titleBySource.values()),
        ]);
        if (cancelled) return;
        retryAfter = batch.retryAfter;

        const mediaIds: number[] = [];
        const sourceByMedia = new Map<number, string[]>();
        const deferred = new Set<string>();
        for (const [source, title] of titleBySource) {
          const res = batch.results?.[title];
          if (
            !res ||
            res.rateLimited ||
            res.mode === "rate_limited" ||
            res.mode === "unavailable"
          ) {
            deferred.add(title);
            continue;
          }
          const mid = typeof res.id === "number" ? res.id : undefined;
          next[source] = {
            matched: Boolean(res.matched),
            mediaId: mid,
            coverImage: res.coverImage || undefined,
          };
          if (res.matched && mid != null) {
            mediaIds.push(mid);
            const arr = sourceByMedia.get(mid) || [];
            arr.push(source);
            sourceByMedia.set(mid, arr);
          }
        }
        anilistDeferredRef.current = deferred;
        if (Object.keys(next).length) {
          const covers = { ...next };
          setAnilistInfo((prev) => ({ ...prev, ...covers }));
        }

        if (anilistLoggedIn && mediaIds.length > 0) {
          try {
            const fresh = anilistForceFreshRef.current;
            anilistForceFreshRef.current = false;
            const episodes: Record<number, number> = {};
            const items: { mediaId: number; episode: number }[] = [];
            for (const it of pending) {
              const mid = next[it.source]?.mediaId;
              const ep = episodeNumberFromLabel(it.episodeLabel);
              if (mid != null && ep != null) {
                episodes[mid] = ep;
                items.push({ mediaId: mid, episode: ep });
              }
            }
            const st = await playerctlApi.anilistListStatus(
              [...new Set(mediaIds)],
              { bypassCache: fresh, episodes, items },
            );
            if (cancelled) return;
            withStatus = true;
            for (const [midStr, info] of Object.entries(st.results || {})) {
              const mid = Number(midStr);
              for (const source of sourceByMedia.get(mid) || []) {
                const prev = next[source] || { matched: true, mediaId: mid };
                next[source] = {
                  ...prev,
                  inList: info.inList,
                  progress: info.progress,
                  status: info.status,
                };
              }
            }
            // Continuous → local episode (Teekyuu 79 → 7) for coloring
            const redirects = st.redirects || {};
            for (const it of pending) {
              const mid = next[it.source]?.mediaId;
              const ep = episodeNumberFromLabel(it.episodeLabel);
              if (mid == null || ep == null) continue;
              const r = redirects[`${mid}:${ep}`];
              if (!r) continue;
              const prev = next[it.source] || { matched: true, mediaId: mid };
              next[it.source] = {
                ...prev,
                mediaId: r.mediaId ?? prev.mediaId,
                effectiveEpisode: r.episode,
                inList: r.inList ?? prev.inList,
                progress: r.progress ?? prev.progress,
                status: r.status ?? prev.status,
                coverImage: r.coverImage || prev.coverImage,
              };
            }
          } catch {
            /* covers still useful */
          }
        }
      } catch {
        /* ignore */
      }
      if (cancelled) return;
      if (withStatus) setAnilistInfo((prev) => ({ ...prev, ...next }));
      // Scheduled only now, so a retry does not cancel the list status request.
      scheduleRetry(retryAfter, Object.keys(next).length > 0);
    };
    void run();
    return () => {
      cancelled = true;
      clearTimeout(retryTimer);
    };
  }, [anilistLoggedIn, items, anilistRefreshTick, anilistRetryTick]);
  return anilistInfo;
}
