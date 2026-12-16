import { useCallback, useEffect, useState } from "react";
import { konkikaiApi } from "@/lib/player/api";
import { isNetworkMediaPath, isResolvableVideoUrl } from "@/lib/player/format";
import { isPageHidden } from "@/lib/player/event-stream";
import { keepIfEqual } from "@/lib/player/key-sets";
import { isPlaylistSeparator } from "@/lib/player/playlist-markers";
import type { MediaItem } from "@/lib/player/types";

function baseName(source: string): string {
  return source.replace(/\\/g, "/").split("/").pop() || "";
}

function addSourceKeys(keys: Set<string>, source: string, base: string) {
  keys.add(source);
  keys.add(base);
  keys.add(base.toLowerCase());
}

function hasSourceKey(keys: Set<string>, source: string): boolean {
  const base = baseName(source);
  return keys.has(source) || keys.has(base) || keys.has(base.toLowerCase());
}

/**
 * Whether a row is a local file that is not found under the media directories,
 * or one that is only partially downloaded.
 */
export function useMissingLocalSources(items: MediaItem[], currentId: string | null) {
  const [missingLocalSources, setMissingLocalSources] = useState<Set<string>>(() => new Set());
  const [partialLocalSources, setPartialLocalSources] = useState<Set<string>>(() => new Set());

  // Local files not found under the media directories, and partial downloads
  useEffect(() => {
    let cancelled = false;
    const paths = items
      .map((it) => it.source)
      .filter(
        (s) => s && !isPlaylistSeparator(s) && !isResolvableVideoUrl(s) && !isNetworkMediaPath(s),
      );
    if (paths.length === 0) {
      setMissingLocalSources(new Set());
      setPartialLocalSources(new Set());
      return;
    }
    // Interval, event and effect checks overlap; only the newest may apply,
    // or a slow older answer would restore rows that turned white meanwhile.
    let latest = 0;
    const check = () => {
      const seq = ++latest;
      void konkikaiApi.mediaAvailable(paths).then(
        (r) => {
          if (cancelled || seq !== latest || !r?.available) return;
          const miss = new Set<string>();
          const partial = new Set<string>();
          for (const p of paths) {
            const base = baseName(p) || p;
            const av = r.available[p] ?? r.available[base];
            if (av === false) addSourceKeys(miss, p, base);
            if (r.partial?.[p] || r.partial?.[base]) addSourceKeys(partial, p, base);
          }
          setMissingLocalSources((prev) => keepIfEqual(prev, miss));
          setPartialLocalSources((prev) => keepIfEqual(prev, partial));
        },
        () => {},
      );
    };
    check();
    const onAvail = () => check();
    window.addEventListener("konkikai-media-available", onAvail);
    // Availability check only: a name the server's media index does not know
    // refreshes it at most every 30 s (`MISS_REFRESH_S`), and switching to a
    // missing item forces a full media-dir rescan server-side.
    // currentId re-runs the check on every switch, so a row that mpv just
    // opened turns white right away.
    const id = window.setInterval(() => {
      if (!isPageHidden()) check();
    }, 30000);
    const onVisible = () => {
      if (!isPageHidden()) check();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      cancelled = true;
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("konkikai-media-available", onAvail);
    };
  }, [items, currentId]);

  const isMissing = useCallback(
    (source: string) => hasSourceKey(missingLocalSources, source),
    [missingLocalSources],
  );
  const isPartial = useCallback(
    (source: string) => hasSourceKey(partialLocalSources, source),
    [partialLocalSources],
  );

  /** Optimistically treat a path as an in-progress download (e.g. just queued). */
  const markPartial = useCallback((source: string) => {
    const base = baseName(source);
    setPartialLocalSources((prev) => {
      const next = new Set(prev);
      addSourceKeys(next, source, base);
      return next;
    });
    setMissingLocalSources((prev) => {
      if (!hasSourceKey(prev, source)) return prev;
      const next = new Set(prev);
      next.delete(source);
      next.delete(base);
      next.delete(base.toLowerCase());
      return next;
    });
  }, []);

  return { isMissing, isPartial, markPartial };
}
