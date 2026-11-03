import { useCallback, useEffect, useState } from "react";
import { playerctlApi } from "@/lib/player/api";
import { isNetworkMediaPath, isResolvableVideoUrl } from "@/lib/player/format";
import { isPlaylistSeparator } from "@/lib/player/playlist-markers";
import type { MediaItem } from "@/lib/player/types";

/** Whether a row is a local file that is not found under the media directories. */
export function useMissingLocalSources(items: MediaItem[], currentId: string | null) {
  const [missingLocalSources, setMissingLocalSources] = useState<Set<string>>(
    () => new Set(),
  );

  // Red text for local files not found under mediaSearchDirectories
  useEffect(() => {
    let cancelled = false;
    const paths = items
      .map((it) => it.source)
      .filter(
        (s) =>
          s &&
          !isPlaylistSeparator(s) &&
          !isResolvableVideoUrl(s) &&
          !isNetworkMediaPath(s),
      );
    if (paths.length === 0) {
      setMissingLocalSources(new Set());
      return;
    }
    // Interval, event and effect checks overlap; only the newest may apply,
    // or a slow older answer would restore rows that turned white meanwhile.
    let latest = 0;
    const check = () => {
      const seq = ++latest;
      void playerctlApi.mediaAvailable(paths).then(
        (r) => {
          if (cancelled || seq !== latest || !r?.available) return;
          const miss = new Set<string>();
          for (const p of paths) {
            const base = p.replace(/\\/g, "/").split("/").pop() || p;
            const av = r.available[p] ?? r.available[base];
            if (av === false) {
              miss.add(p);
              miss.add(base);
              miss.add(base.toLowerCase());
            }
          }
          setMissingLocalSources(miss);
        },
        () => {},
      );
    };
    check();
    const onAvail = () => check();
    window.addEventListener("simulplay-media-available", onAvail);
    // Availability check only — full media-dir rescan is throttled to 10min
    // server-side and force-triggered on switch to a missing item.
    // currentId re-runs the check on every switch, so a row that mpv just
    // opened turns white right away.
    const id = window.setInterval(check, 30000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
      window.removeEventListener("simulplay-media-available", onAvail);
    };
  }, [items, currentId]);

  return useCallback(
    (source: string) => {
      const base = source.replace(/\\/g, "/").split("/").pop() || "";
      return (
        missingLocalSources.has(source) ||
        missingLocalSources.has(base) ||
        missingLocalSources.has(base.toLowerCase())
      );
    },
    [missingLocalSources],
  );
}
