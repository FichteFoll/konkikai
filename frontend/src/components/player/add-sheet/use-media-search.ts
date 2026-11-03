import { useEffect, useRef, useState } from "react";
import { playerctlApi, type FtpSearchHit, type MediaSearchHit } from "@/lib/player/api";

/** Local media dirs vs FTP catalog (API only — never walks FTP). */
export type SearchMode = "local" | "ftp";

/** Debounced filename search, either in the local media directories or in the FTP catalog. */
export function useMediaSearch(mode: SearchMode, localAvailable: boolean) {
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<MediaSearchHit[]>([]);
  const [ftpHits, setFtpHits] = useState<FtpSearchHit[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [truncated, setTruncated] = useState(false);
  /** Only the latest search may apply its results. */
  const seqRef = useRef(0);

  const searching = query.trim().length >= 2;

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) {
      setHits([]);
      setFtpHits([]);
      setError(null);
      setTruncated(false);
      setLoading(false);
      return;
    }
    const seq = ++seqRef.current;
    setLoading(true);
    setError(null);
    // Drop the other mode's hit list so results never mix across Local/FTP.
    if (mode === "ftp") setHits([]);
    else setFtpHits([]);
    const handle = window.setTimeout(() => {
      if (mode === "ftp") {
        void playerctlApi
          .ftpSearch(q)
          .then((res) => {
            if (seq !== seqRef.current) return;
            if (!res.ok) {
              setFtpHits([]);
              setHits([]);
              setError(res.message || res.error || "FTP search unavailable");
              setTruncated(false);
              return;
            }
            setFtpHits(Array.isArray(res.results) ? res.results : []);
            setHits([]);
            setTruncated(Boolean(res.truncated));
          })
          .catch((e) => {
            if (seq !== seqRef.current) return;
            setFtpHits([]);
            setHits([]);
            setError(e instanceof Error ? e.message : "FTP search failed");
          })
          .finally(() => {
            if (seq !== seqRef.current) return;
            setLoading(false);
          });
      } else {
        if (!localAvailable) {
          setLoading(false);
          return;
        }
        void playerctlApi
          .mediaSearch(q)
          .then((res) => {
            if (seq !== seqRef.current) return;
            setHits(Array.isArray(res.results) ? res.results : []);
            setFtpHits([]);
            setTruncated(Boolean(res.truncated));
          })
          .catch((e) => {
            if (seq !== seqRef.current) return;
            setHits([]);
            setFtpHits([]);
            setError(e instanceof Error ? e.message : "Search failed");
          })
          .finally(() => {
            if (seq !== seqRef.current) return;
            setLoading(false);
          });
      }
    }, 220);
    return () => window.clearTimeout(handle);
  }, [localAvailable, query, mode]);

  return {
    query,
    setQuery,
    /** The query is long enough to search. */
    searching,
    hits,
    ftpHits,
    loading,
    error,
    truncated,
  };
}
