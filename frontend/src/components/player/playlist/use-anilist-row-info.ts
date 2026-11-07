import { useEffect, useRef, useState } from "react";
import { subscribeTopic } from "@/lib/player/event-stream";
import { playerctlApi } from "@/lib/player/api";
import { episodeNumberFromLabel } from "@/lib/player/anilist-tones";
import type { MediaItem } from "@/lib/player/types";
import { seriesTitleForAnilist } from "@/lib/player/use-anilist-sync";

/** Upper bound of the doubling delay between lookups of deferred AniList titles. */
const ANILIST_RETRY_MAX_S = 120;

/**
 * How often to re-fetch MediaList progress/status for titles already matched.
 * Match results stay in the client map; only list fields are refreshed.
 * Backend list cache TTL is 6h; this keeps playlist colors much fresher.
 */
const LIST_STATUS_REFRESH_MS = 5 * 60 * 1000;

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

type ProgressDetail = {
  mediaId?: number;
  episode?: number;
  status?: string | null;
};

/**
 * AniList info of the playlist rows by source: covers for every match,
 * list progress and status for color hints when logged in.
 *
 * Match results are kept across playlist reshuffles; only new sources are
 * looked up. List progress is refreshed on a timer, after a progress toast,
 * and when the user flushes the cache — not wiped on every items change.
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
  /** Latest info map for skip decisions without re-running match on every paint. */
  const infoRef = useRef(anilistInfo);
  infoRef.current = anilistInfo;
  /** Periodic list-status refresh without rematching. */
  const [listStatusTick, setListStatusTick] = useState(0);
  const lastStatusTickRef = useRef(-1);

  useEffect(() => {
    const onFlush = () => {
      anilistForceFreshRef.current = true;
      setAnilistInfo({});
      setAnilistRefreshTick((n) => n + 1);
    };
    window.addEventListener("pctl-anilist-cache-flushed", onFlush);
    return () => window.removeEventListener("pctl-anilist-cache-flushed", onFlush);
  }, []);

  // Apply progress written by the host (toast / SSE) so episode colors move
  // as soon as AniList is updated, including before the next auto-switch paints.
  useEffect(() => {
    const applyProgress = (detail: ProgressDetail) => {
      const mediaId = detail.mediaId;
      if (typeof mediaId !== "number") return;
      const episode = typeof detail.episode === "number" ? detail.episode : undefined;
      const status = detail.status;
      setAnilistInfo((prev) => {
        let changed = false;
        const next: Record<string, AnilistRowInfo> = { ...prev };
        for (const [source, info] of Object.entries(prev)) {
          if (info.mediaId !== mediaId) continue;
          next[source] = {
            ...info,
            inList: true,
            progress: episode ?? info.progress,
            status: status ?? info.status,
          };
          changed = true;
        }
        return changed ? next : prev;
      });
    };
    const onProgress = (ev: Event) => {
      applyProgress((ev as CustomEvent<ProgressDetail>).detail || {});
    };
    window.addEventListener("pctl-anilist-progress", onProgress);
    // Account / watch settings changes: re-pull list status for known media.
    const unsub = subscribeTopic("anilist", () => {
      anilistForceFreshRef.current = true;
      setListStatusTick((n) => n + 1);
    });
    return () => {
      window.removeEventListener("pctl-anilist-progress", onProgress);
      unsub();
    };
  }, []);

  useEffect(() => {
    if (!anilistLoggedIn) return;
    const id = window.setInterval(() => setListStatusTick((n) => n + 1), LIST_STATUS_REFRESH_MS);
    return () => window.clearInterval(id);
  }, [anilistLoggedIn]);

  // Drop rows that left the playlist; keep the rest so reshuffles do not flash.
  useEffect(() => {
    const alive = new Set(items.map((it) => it.source));
    setAnilistInfo((prev) => {
      let changed = false;
      const next: Record<string, AnilistRowInfo> = {};
      for (const [source, info] of Object.entries(prev)) {
        if (alive.has(source)) next[source] = info;
        else changed = true;
      }
      return changed ? next : prev;
    });
  }, [items]);

  // Match only unknown titles; when logged in, refresh list status as needed.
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
      const forceFresh = anilistForceFreshRef.current;
      const pending = items.filter((it) => !/^\s*-{10,}/.test(it.source));
      const cached = infoRef.current;

      // --- Match pass: only sources we do not already know (unless retry/force) ---
      const titleBySource = new Map<string, string>();
      for (const it of pending) {
        const title = seriesTitleForAnilist(it);
        if (!title || title.length < 2) continue;
        if (retryOnly && !anilistDeferredRef.current.has(title)) continue;
        const prior = cached[it.source];
        if (
          !forceFresh &&
          !retryOnly &&
          prior &&
          typeof prior.matched === "boolean"
        ) {
          continue;
        }
        titleBySource.set(it.source, title);
      }

      let retryAfter: number | null | undefined;
      const nextMatches: Record<string, AnilistRowInfo> = {};

      if (titleBySource.size > 0) {
        try {
          const batch = await playerctlApi.anilistMatchBatch([...new Set(titleBySource.values())]);
          if (cancelled) return;
          retryAfter = batch.retryAfter;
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
            nextMatches[source] = {
              matched: Boolean(res.matched),
              mediaId: mid,
              coverImage: res.coverImage || undefined,
            };
          }
          anilistDeferredRef.current = deferred;
          if (Object.keys(nextMatches).length) {
            setAnilistInfo((prev) => ({ ...prev, ...nextMatches }));
            for (const [source, info] of Object.entries(nextMatches)) {
              cached[source] = { ...cached[source], ...info };
            }
          }
        } catch {
          /* ignore */
        }
      } else if (!retryOnly) {
        anilistDeferredRef.current = new Set();
      }

      // --- List status: all matched media currently in the playlist ---
      if (!anilistLoggedIn) {
        if (forceFresh) anilistForceFreshRef.current = false;
        scheduleRetry(retryAfter, Object.keys(nextMatches).length > 0);
        return;
      }

      const sourceByMedia = new Map<number, string[]>();
      const episodes: Record<number, number> = {};
      const reqItems: { mediaId: number; episode: number }[] = [];
      for (const it of pending) {
        const info = cached[it.source] || nextMatches[it.source];
        const mid = info?.mediaId;
        if (mid == null || !info?.matched) continue;
        const arr = sourceByMedia.get(mid) || [];
        arr.push(it.source);
        sourceByMedia.set(mid, arr);
        const ep = episodeNumberFromLabel(it.episodeLabel);
        if (ep != null) {
          episodes[mid] = ep;
          reqItems.push({ mediaId: mid, episode: ep });
        }
      }
      if (sourceByMedia.size === 0) {
        if (forceFresh) anilistForceFreshRef.current = false;
        scheduleRetry(retryAfter, Object.keys(nextMatches).length > 0);
        return;
      }

      const statusTickFired = listStatusTick !== lastStatusTickRef.current;
      const needsStatus =
        forceFresh
        || statusTickFired
        || [...sourceByMedia.keys()].some((mid) => {
          const sources = sourceByMedia.get(mid) || [];
          return sources.some((s) => cached[s]?.progress === undefined);
        });
      if (!needsStatus && Object.keys(nextMatches).length === 0) {
        scheduleRetry(retryAfter, false);
        return;
      }

      try {
        anilistForceFreshRef.current = false;
        lastStatusTickRef.current = listStatusTick;
        const statusRes = await playerctlApi.anilistListStatus([...sourceByMedia.keys()], {
          bypassCache: forceFresh || statusTickFired,
          episodes,
          items: reqItems,
        });
        if (cancelled) return;
        const statusPatch: Record<string, AnilistRowInfo> = {};
        for (const [midStr, info] of Object.entries(statusRes.results || {})) {
          const mid = Number(midStr);
          for (const source of sourceByMedia.get(mid) || []) {
            const prev = cached[source] || nextMatches[source] || { matched: true, mediaId: mid };
            statusPatch[source] = {
              ...prev,
              mediaId: mid,
              matched: true,
              inList: info.inList,
              progress: info.progress,
              status: info.status,
            };
          }
        }
        for (const it of pending) {
          const mid = (statusPatch[it.source] || cached[it.source] || nextMatches[it.source])?.mediaId;
          const ep = episodeNumberFromLabel(it.episodeLabel);
          if (mid == null || ep == null) continue;
          const r = statusRes.redirects?.[`${mid}:${ep}`];
          if (!r) continue;
          const prev = statusPatch[it.source] || cached[it.source] || nextMatches[it.source] || {
            matched: true,
            mediaId: mid,
          };
          statusPatch[it.source] = {
            ...prev,
            mediaId: r.mediaId ?? prev.mediaId,
            effectiveEpisode: r.episode,
            inList: r.inList ?? prev.inList,
            progress: r.progress ?? prev.progress,
            status: r.status ?? prev.status,
            coverImage: r.coverImage || prev.coverImage,
          };
        }
        if (Object.keys(statusPatch).length) {
          setAnilistInfo((prev) => ({ ...prev, ...statusPatch }));
        }
      } catch {
        /* covers / matches still useful */
      }
      scheduleRetry(retryAfter, Object.keys(nextMatches).length > 0);
    };

    void run();
    return () => {
      cancelled = true;
      clearTimeout(retryTimer);
    };
  }, [anilistLoggedIn, items, anilistRefreshTick, anilistRetryTick, listStatusTick]);

  return anilistInfo;
}
