import { useCallback, useEffect, useState } from "react";
import { playerctlApi, type MediaListEntry } from "@/lib/player/api";

/** Folder browsing in the server's media directories. */
export function useMediaBrowser(active: boolean) {
  const [roots, setRoots] = useState<string[]>([]);
  const [rootIndex, setRootIndex] = useState(0);
  const [relPath, setRelPath] = useState("");
  const [entries, setEntries] = useState<MediaListEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [available, setAvailable] = useState(true);

  const loadList = useCallback(async (root: number, relative: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await playerctlApi.mediaList(root, relative);
      setEntries(Array.isArray(res.entries) ? res.entries : []);
      setRelPath(res.path ?? relative);
    } catch (e) {
      setEntries([]);
      setError(e instanceof Error ? e.message : "Could not list folder");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        const res = await playerctlApi.mediaRoots();
        const list = Array.isArray(res.roots) ? res.roots : [];
        setRoots(list);
        setAvailable(true);
        if (list.length === 0) {
          setError("No media directories configured on the server.");
        }
      } catch {
        setAvailable(false);
        setRoots([]);
        setError(null);
      }
    })();
  }, []);

  useEffect(() => {
    if (!active || !available || roots.length === 0) return;
    void loadList(rootIndex, relPath);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- navigation loads its path itself
  }, [active, available, roots, rootIndex]);

  const segments = relPath ? relPath.split("/").filter(Boolean) : [];

  const navigate = (next: string) => {
    setRelPath(next);
    void loadList(rootIndex, next);
  };

  return {
    roots,
    rootIndex,
    relPath,
    segments,
    entries,
    loading,
    error,
    /** False when the server has no media browser. */
    available,
    selectRoot: (index: number) => {
      setRootIndex(index);
      setRelPath("");
    },
    goRoot: () => navigate(""),
    goCrumb: (index: number) => navigate(segments.slice(0, index + 1).join("/")),
    openDir: (name: string) => navigate(relPath ? `${relPath}/${name}` : name),
    clear: () => {
      setRelPath("");
      setEntries([]);
    },
  };
}

export function rootLabel(root: string) {
  return root.split(/[/\\]/).filter(Boolean).pop() || root;
}
