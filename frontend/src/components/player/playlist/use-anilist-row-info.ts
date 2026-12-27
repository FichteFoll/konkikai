import { useEffect, useRef, useState } from "react";
import { isPageHidden, subscribeTopic } from "@/lib/player/event-stream";
import { konkikaiApi } from "@/lib/player/api";
import { normalizeScoreFormat, type ScoreFormat } from "@/lib/player/anilist-score";
import type { AnilistTitleNames } from "@/lib/player/anilist-title-language";
import { canMatch, linkTitleChanged, rowsBySource, shownLinkTitle } from "@/lib/player/link-match";
import type { MediaItem } from "@/lib/player/types";

/** Upper bound of the doubling delay between lookups of deferred AniList sources. */
const ANILIST_RETRY_MAX_S = 120;

/** Coalesces a burst of playlist changes into one lookup. */
const ANILIST_LOOKUP_DEBOUNCE_MS = 300;

/**
 * How many sources the info map keeps before it forgets those no longer shown.
 * Kept info lets a tab switched back to show titles and covers at once.
 */
const ANILIST_INFO_KEEP = 1000;

/** Retry hint when the list status request itself fails. */
const LIST_STATUS_ERROR_RETRY_S = 5;

/**
 * How often to re-read MediaList progress/status for sources already matched.
 * Match results stay in the client map; only list fields are refreshed.
 * The backend answers from its shared collection and decides itself when to refetch it.
 */
const LIST_STATUS_REFRESH_MS = 5 * 60 * 1000;

/**
 * AniList match (server-side, cached there) + list status (logged in only) of a row.
 * The backend resolves the row's source; `mediaId` and `effectiveEpisode` are its
 * progress target, which list status, marking and episode colors refer to.
 */
export type AnilistRowInfo = {
  /** The series match of the source. */
  seriesId?: number;
  /** The progress target: the series match after anime-relations. */
  mediaId?: number;
  coverImage?: string;
  /** Titles of the matched media by language. */
  names?: AnilistTitleNames;
  matched: boolean;
  inList?: boolean;
  progress?: number | null;
  status?: string | null;
  /** The user's score in `scoreFormat`; 0 when unscored. */
  score?: number | null;
  scoreFormat?: ScoreFormat;
  /** Total episodes on AniList, null when unknown. */
  episodes?: number | null;
  /** The backend deferred the lookup; it is retried. */
  deferred?: boolean;
  /** The backend's episode of the source, in the file's own numbering. */
  episode?: number;
  /** The backend's target episode: `episode` after anime-relations, on `mediaId`. */
  effectiveEpisode?: number;
  /** The `shownLinkTitle` a video link was matched with; another one is matched again. */
  linkTitle?: string;
};

/** The fields of a row that the list status pass sets. */
type ListStatusFields = Pick<
  AnilistRowInfo,
  "inList" | "progress" | "status" | "score" | "scoreFormat" | "episodes"
>;

type ProgressDetail = {
  mediaId?: number;
  episode?: number;
  status?: string | null;
};

type AnilistTopicPayload = {
  rev: unknown;
  watchEnabled: unknown;
  listRev: unknown;
  mappingRev: unknown;
};

function anilistTopicPayload(data: unknown): AnilistTopicPayload {
  const d = typeof data === "object" && data !== null ? (data as Record<string, unknown>) : {};
  return { rev: d.rev, watchEnabled: d.watchEnabled, listRev: d.listRev, mappingRev: d.mappingRev };
}

function anilistTopicChanged(prev: AnilistTopicPayload | null, next: AnilistTopicPayload): boolean {
  return (
    prev === null
    || prev.listRev !== next.listRev
    || prev.mappingRev !== next.mappingRev
    || prev.rev !== next.rev
    || prev.watchEnabled !== next.watchEnabled
  );
}

/** Inputs of a lookup run other than the retry tick. */
type RunInputs = {
  items: MediaItem[];
  loggedIn: boolean;
  refreshTick: number;
  statusTick: number;
};

function sameRunInputs(a: RunInputs, b: RunInputs): boolean {
  return (
    a.items === b.items
    && a.loggedIn === b.loggedIn
    && a.refreshTick === b.refreshTick
    && a.statusTick === b.statusTick
  );
}

/**
 * AniList info of the playlist rows by source: covers for every match,
 * list progress and status for color hints when logged in.
 *
 * Match results are kept across playlist reshuffles and for rows that left,
 * so a tab switched back shows them at once; only new sources are looked up,
 * and links to video sites whose title arrived or changed.
 * List progress is refreshed on a timer, when the backend's list revision changes,
 * after a progress toast, and when the user flushes the cache - not wiped on every items change.
 */
export function useAnilistRowInfo(items: MediaItem[], anilistLoggedIn: boolean) {
  const [anilistInfo, setAnilistInfo] = useState<Record<string, AnilistRowInfo>>({});
  /** Bumped when user flushes AniList list cache from settings. */
  const [anilistRefreshTick, setAnilistRefreshTick] = useState(0);
  const anilistForceFreshRef = useRef(false);
  /** A manual mapping changed: rematch every row, keeping the shown info meanwhile. */
  const anilistRematchRef = useRef(false);
  /** Bumped to look up sources the backend deferred (rate limit, AniList down). */
  const [anilistRetryTick, setAnilistRetryTick] = useState(0);
  const anilistRetryAttemptRef = useRef(0);
  /** Sources the last lookup deferred; a retry run asks only for these. */
  const anilistDeferredRef = useRef<Set<string>>(new Set());
  /** Inputs of the last run that actually started, to tell retry-only runs apart. */
  const lastRetryTickRef = useRef(anilistRetryTick);
  const lastRunInputsRef = useRef<RunInputs | null>(null);
  /** The last list status pass got no status for some ids, or failed. */
  const statusRetryRef = useRef(false);
  /** Latest info map for skip decisions without re-running match on every paint. */
  const infoRef = useRef(anilistInfo);
  infoRef.current = anilistInfo;
  /** Periodic list-status refresh without rematching. */
  const [listStatusTick, setListStatusTick] = useState(0);
  const lastStatusTickRef = useRef(-1);
  const lastAnilistTopicRef = useRef<AnilistTopicPayload | null>(null);
  const lastParseSettingsRevRef = useRef<number | null>(null);
  /** Sources of the last run, to tell rows that came back with kept info. */
  const lastRunSourcesRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    const onFlush = () => {
      anilistForceFreshRef.current = true;
      setAnilistInfo({});
      setAnilistRefreshTick((n) => n + 1);
    };
    window.addEventListener("konkikai-anilist-cache-flushed", onFlush);
    return () => window.removeEventListener("konkikai-anilist-cache-flushed", onFlush);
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
    window.addEventListener("konkikai-anilist-progress", onProgress);
    // Account, watch setting or cached list changes: re-read list status for known media.
    // The stream does not replay the last value, so the first message counts as a change.
    const unsub = subscribeTopic("anilist", (data) => {
      const next = anilistTopicPayload(data);
      const prev = lastAnilistTopicRef.current;
      if (!anilistTopicChanged(prev, next)) return;
      if (prev !== null && prev.mappingRev !== next.mappingRev) anilistRematchRef.current = true;
      lastAnilistTopicRef.current = next;
      setListStatusTick((n) => n + 1);
    });
    // Changed parse settings (file name rules, series titles, AniList catalog titles)
    // can change what a source matches: rematch every row.
    // The stream sends the current revision first, which is not a change.
    const unsubParsing = subscribeTopic("parsing", (data) => {
      const rev = (data as { rev?: unknown } | null)?.rev;
      if (typeof rev !== "number") return;
      const prev = lastParseSettingsRevRef.current;
      lastParseSettingsRevRef.current = rev;
      if (prev === null || prev === rev) return;
      anilistRematchRef.current = true;
      setListStatusTick((n) => n + 1);
    });
    return () => {
      window.removeEventListener("konkikai-anilist-progress", onProgress);
      unsub();
      unsubParsing();
    };
  }, []);

  useEffect(() => {
    if (!anilistLoggedIn) return;
    let skipped = false;
    const id = window.setInterval(() => {
      if (isPageHidden()) {
        skipped = true;
        return;
      }
      setListStatusTick((n) => n + 1);
    }, LIST_STATUS_REFRESH_MS);
    const onVisible = () => {
      if (isPageHidden() || !skipped) return;
      skipped = false;
      setListStatusTick((n) => n + 1);
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [anilistLoggedIn]);

  // Rows that left keep their info, so that a reshuffle or a tab switched back does not flash,
  // until the map grows past ANILIST_INFO_KEEP: then only the current rows' info stays.
  useEffect(() => {
    const alive = new Set(items.map((it) => it.source));
    setAnilistInfo((prev) => {
      if (Object.keys(prev).length <= ANILIST_INFO_KEEP) return prev;
      let changed = false;
      const next: Record<string, AnilistRowInfo> = {};
      for (const [source, info] of Object.entries(prev)) {
        if (alive.has(source)) next[source] = info;
        else changed = true;
      }
      return changed ? next : prev;
    });
  }, [items]);

  // Match only unknown sources; when logged in, refresh list status as needed.
  useEffect(() => {
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    /**
     * Called exactly once per run, so at most one retry timer exists.
     * A pending list status retry bumps the status tick instead of the retry
     * tick, so that the retry is a full run and re-reads list status.
     */
    const scheduleRetry = (
      retryAfter: number | null | undefined,
      progressed: boolean,
      statusRetryAfter?: number,
    ) => {
      if (cancelled) return;
      const hint = statusRetryAfter == null ? retryAfter : Math.max(retryAfter ?? 0, statusRetryAfter);
      if (hint == null) {
        anilistRetryAttemptRef.current = 0;
        return;
      }
      if (progressed) anilistRetryAttemptRef.current = 0;
      const attempt = anilistRetryAttemptRef.current++;
      const backoff = Math.min(ANILIST_RETRY_MAX_S, 2 ** attempt * 2);
      const delay = Math.max(hint, backoff) * 1000;
      retryTimer = setTimeout(() => {
        if (statusRetryAfter == null) setAnilistRetryTick((n) => n + 1);
        else setListStatusTick((n) => n + 1);
      }, delay);
    };

    const run = async (retryOnly: boolean) => {
      const forceFresh = anilistForceFreshRef.current;
      const rematch = anilistRematchRef.current;
      const pending = items.filter((it) => !/^\s*-{10,}/.test(it.source));
      const cached = infoRef.current;
      // Kept info of rows that came back missed the list status passes while they were away.
      const lastSources = lastRunSourcesRef.current;
      const returned = pending.some(
        (it) => !lastSources.has(it.source) && cached[it.source]?.progress !== undefined,
      );
      lastRunSourcesRef.current = new Set(pending.map((it) => it.source));

      const rows = rowsBySource(pending);
      // A link whose title is no longer known, as after the lookup was switched off, has no match.
      const untitled = [...rows.values()]
        .filter((it) => !canMatch(it) && cached[it.source])
        .map((it) => it.source);
      if (untitled.length) {
        // Always a new map: `cached` may be `prev` itself, which has lost the sources by then.
        setAnilistInfo((prev) => {
          const next = { ...prev };
          for (const source of untitled) delete next[source];
          return next;
        });
        for (const source of untitled) delete cached[source];
      }

      // --- Match pass: only sources we do not already know (unless retry/force) ---
      const toMatch = new Set<string>();
      for (const it of rows.values()) {
        if (!canMatch(it)) continue;
        if (retryOnly && !anilistDeferredRef.current.has(it.source)) continue;
        const prior = cached[it.source];
        if (
          !forceFresh &&
          !rematch &&
          !retryOnly &&
          prior &&
          typeof prior.matched === "boolean" &&
          !prior.deferred &&
          !linkTitleChanged(it, prior)
        ) {
          continue;
        }
        toMatch.add(it.source);
      }

      let retryAfter: number | null | undefined;
      const nextMatches: Record<string, AnilistRowInfo> = {};

      if (toMatch.size > 0) {
        try {
          const batch = await konkikaiApi.anilistMatchBatch([...toMatch]);
          if (cancelled) return;
          retryAfter = batch.retryAfter;
          const deferred = new Set<string>();
          for (const source of toMatch) {
            const res = batch.results?.[source];
            if (
              !res ||
              res.rateLimited ||
              res.mode === "rate_limited" ||
              res.mode === "unavailable"
            ) {
              deferred.add(source);
              continue;
            }
            const row = rows.get(source);
            const seriesId = typeof res.id === "number" ? res.id : undefined;
            nextMatches[source] = {
              matched: Boolean(res.matched),
              seriesId,
              mediaId: res.target?.mediaId ?? seriesId,
              episode: res.episode ?? undefined,
              effectiveEpisode: res.target?.episode,
              coverImage: res.target?.coverImage || res.coverImage || undefined,
              names: res.names,
              linkTitle: row && shownLinkTitle(row),
            };
          }
          anilistDeferredRef.current = deferred;
          if (Object.keys(nextMatches).length || deferred.size) {
            setAnilistInfo((prev) => {
              const next = { ...prev, ...nextMatches };
              for (const source of deferred) {
                if (prev[source]?.mediaId !== undefined) continue;
                next[source] = { matched: false, deferred: true };
              }
              return next;
            });
            for (const [source, info] of Object.entries(nextMatches)) {
              cached[source] = info;
            }
          }
        } catch {
          if (cancelled) return;
        }
      } else if (!retryOnly) {
        anilistDeferredRef.current = new Set();
      }

      // --- List status: all matched media currently in the playlist ---
      if (!anilistLoggedIn) {
        if (forceFresh) anilistForceFreshRef.current = false;
        anilistRematchRef.current = false;
        scheduleRetry(retryAfter, Object.keys(nextMatches).length > 0);
        return;
      }

      const sourceByMedia = new Map<number, string[]>();
      for (const it of pending) {
        const info = cached[it.source] || nextMatches[it.source];
        const mid = info?.mediaId;
        if (mid == null || !info?.matched) continue;
        const arr = sourceByMedia.get(mid) || [];
        arr.push(it.source);
        sourceByMedia.set(mid, arr);
      }
      if (sourceByMedia.size === 0) {
        if (forceFresh) anilistForceFreshRef.current = false;
        anilistRematchRef.current = false;
        scheduleRetry(retryAfter, Object.keys(nextMatches).length > 0);
        return;
      }

      const statusTickFired = listStatusTick !== lastStatusTickRef.current;
      const needsStatus =
        forceFresh
        || rematch
        || statusTickFired
        || statusRetryRef.current
        || returned
        || [...sourceByMedia.keys()].some((mid) => {
          const sources = sourceByMedia.get(mid) || [];
          return sources.some((s) => cached[s]?.progress === undefined);
        });
      if (!needsStatus && Object.keys(nextMatches).length === 0) {
        anilistRematchRef.current = false;
        scheduleRetry(retryAfter, false);
        return;
      }

      // Consumed only once this pass's answer applies: a pass cancelled in flight
      // leaves them set, so the next run still re-reads status (bypassing after a flush).
      const consumeStatusMarkers = () => {
        anilistForceFreshRef.current = false;
        anilistRematchRef.current = false;
        statusRetryRef.current = false;
        lastStatusTickRef.current = listStatusTick;
      };
      let statusRetryAfter: number | undefined;
      try {
        // Only a cache flush bypasses the backend's shared list collection.
        const statusRes = await konkikaiApi.anilistListStatus([...sourceByMedia.keys()], {
          bypassCache: forceFresh,
        });
        if (cancelled) return;
        consumeStatusMarkers();
        if (typeof statusRes.retryAfter === "number") {
          statusRetryRef.current = true;
          statusRetryAfter = statusRes.retryAfter;
        }
        const statusPatch: Record<string, ListStatusFields> = {};
        const scoreFormat = normalizeScoreFormat(statusRes.scoreFormat);
        for (const [midStr, info] of Object.entries(statusRes.results || {})) {
          const mid = Number(midStr);
          for (const source of sourceByMedia.get(mid) || []) {
            statusPatch[source] = {
              inList: info.inList,
              progress: info.progress,
              status: info.status,
              score: info.score,
              scoreFormat,
              episodes: info.episodes,
            };
          }
        }
        if (Object.keys(statusPatch).length) {
          // Applied to the current info, so every other field stays the latest match's.
          setAnilistInfo((prev) => {
            const next = { ...prev };
            for (const [source, fields] of Object.entries(statusPatch)) {
              if (prev[source]) next[source] = { ...prev[source], ...fields };
            }
            return next;
          });
        }
      } catch {
        if (cancelled) return;
        // Covers and matches stay useful; rows keep their last list status.
        consumeStatusMarkers();
        statusRetryRef.current = true;
        statusRetryAfter = LIST_STATUS_ERROR_RETRY_S;
      }
      scheduleRetry(retryAfter, Object.keys(nextMatches).length > 0, statusRetryAfter);
    };

    // Decided when the run starts, against the last run that started: a debounced
    // run cancelled by a later change must not leave a retry-only marker behind,
    // or the next run would skip the sources that change added.
    const startRun = () => {
      const inputs: RunInputs = {
        items,
        loggedIn: anilistLoggedIn,
        refreshTick: anilistRefreshTick,
        statusTick: listStatusTick,
      };
      const lastInputs = lastRunInputsRef.current;
      const retryOnly =
        anilistRetryTick !== lastRetryTickRef.current
        && lastInputs !== null
        && sameRunInputs(lastInputs, inputs);
      lastRetryTickRef.current = anilistRetryTick;
      lastRunInputsRef.current = inputs;
      void run(retryOnly);
    };

    const debounceTimer = setTimeout(startRun, ANILIST_LOOKUP_DEBOUNCE_MS);
    return () => {
      cancelled = true;
      clearTimeout(debounceTimer);
      clearTimeout(retryTimer);
    };
  }, [anilistLoggedIn, items, anilistRefreshTick, anilistRetryTick, listStatusTick]);

  return anilistInfo;
}
