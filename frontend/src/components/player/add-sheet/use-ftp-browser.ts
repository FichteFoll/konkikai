import { useCallback, useEffect, useState } from "react";
import { playerctlApi, type MediaListEntry } from "@/lib/player/api";

export function joinFtpPath(dir: string, name: string) {
  const base = dir.replace(/\/+$/, "") || "";
  return `${base}/${name}`.replace(/\/+/g, "/") || `/${name}`;
}

/** Folder browsing on the FTP server, one folder at a time. */
export function useFtpBrowser(active: boolean) {
  /** Current FTP browse path (absolute-style). */
  const [path, setPath] = useState("/");
  const [entries, setEntries] = useState<MediaListEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (next: string, refresh = false) => {
    setLoading(true);
    setError(null);
    try {
      const res = await playerctlApi.ftpList(next || "/", refresh);
      if (!res.ok) {
        setEntries([]);
        setError(res.message || res.error || "FTP list failed");
        return;
      }
      setEntries(Array.isArray(res.entries) ? res.entries : []);
      setPath(res.path || next || "/");
    } catch (e) {
      setEntries([]);
      setError(e instanceof Error ? e.message : "FTP list failed");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!active) return;
    void load(path || "/");
    // eslint-disable-next-line react-hooks/exhaustive-deps -- navigation loads its path itself
  }, [active]);

  const segments = path.split("/").filter(Boolean);

  const navigate = (next: string) => {
    setPath(next);
    void load(next);
  };

  return {
    path,
    segments,
    entries,
    loading,
    error,
    goRoot: () => navigate("/"),
    goCrumb: (index: number) => navigate("/" + segments.slice(0, index + 1).join("/")),
    openDir: (name: string) => navigate(joinFtpPath(path, name)),
    refresh: () => void load(path, true),
    reset: () => setPath("/"),
  };
}
