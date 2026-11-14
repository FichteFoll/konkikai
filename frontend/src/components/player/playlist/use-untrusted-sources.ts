import { useCallback, useEffect, useState } from "react";
import { playerctlApi } from "@/lib/player/api";
import { TRUSTED_DOMAINS_CHANGED } from "@/lib/player/trusted-domains";
import type { MediaItem } from "@/lib/player/types";

/**
 * Whether a row is a URL on a domain that is not trusted,
 * which the backend opens only when it is picked in this client.
 * The backend decides, so that its matching rules exist only once.
 */
export function useUntrustedSources(items: MediaItem[]) {
  const [untrusted, setUntrusted] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    const urls = items.map((it) => it.source).filter((s) => s.includes("://"));
    if (urls.length === 0) {
      setUntrusted(new Set());
      return;
    }
    let cancelled = false;
    let latest = 0;
    const check = () => {
      const seq = ++latest;
      void playerctlApi.untrustedUrls(urls).then(
        (r) => {
          if (!cancelled && seq === latest) setUntrusted(new Set(r.untrusted ?? []));
        },
        () => {},
      );
    };
    check();
    window.addEventListener(TRUSTED_DOMAINS_CHANGED, check);
    return () => {
      cancelled = true;
      window.removeEventListener(TRUSTED_DOMAINS_CHANGED, check);
    };
  }, [items]);

  return useCallback((source: string) => untrusted.has(source), [untrusted]);
}
