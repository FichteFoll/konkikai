import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronRight,
  Folder,
  FolderOpen,
  Film,
  Home,
  Loader2,
  Search,
  X,
} from "lucide-react";
import { toast } from "sonner";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  playerctlApi,
  type MediaListEntry,
  type MediaSearchHit,
  type FtpSearchHit,
} from "@/lib/player/api";
import { playlistHasSeparator, usePlayerStore } from "@/lib/player/store";
import type { MediaItem } from "@/lib/player/types";
import { cn } from "@/lib/utils";
import { AniListIcon, MediaLinksMenu } from "@/components/player/media-links-menu";
import { lookupQueryFromFilename } from "@/lib/player/lookup-query";

const COPY_HOLD_MS = 480;
const COPY_MOVE_CANCEL_PX = 10;

export function AddSheet({
  open,
  onOpenChange,
  onAdd,
  anilistUsername = "",
  anilistLoggedIn = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAdd: (value: string) => MediaItem | null;
  anilistUsername?: string;
  anilistLoggedIn?: boolean;
}) {
  const playNextMany = usePlayerStore((s) => s.playNextMany);
  const playlistPaths = usePlayerStore((s) => s.playlistPaths);
  const queueOrNextLabel = playlistHasSeparator(playlistPaths) ? "Queue" : "Next";

  const [value, setValue] = useState("");

  const [roots, setRoots] = useState<string[]>([]);
  const [rootIndex, setRootIndex] = useState(0);
  const [relPath, setRelPath] = useState("");
  const [entries, setEntries] = useState<MediaListEntry[]>([]);
  const [browseLoading, setBrowseLoading] = useState(false);
  const [browseError, setBrowseError] = useState<string | null>(null);
  const [browseAvailable, setBrowseAvailable] = useState(true);

  const [selected, setSelected] = useState<Set<string>>(() => new Set());

  const [searchQ, setSearchQ] = useState("");
  const [searchHits, setSearchHits] = useState<MediaSearchHit[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [searchTruncated, setSearchTruncated] = useState(false);
  const searchSeq = useRef(0);

  /** Local media dirs vs FTP catalog (API only — never walks FTP). */
  const [searchMode, setSearchMode] = useState<"local" | "ftp">("local");
  /** Pseudo-root tab for FTP search hub. */
  const [ftpTab, setFtpTab] = useState(false);
  /** Current FTP browse path (absolute-style). */
  const [ftpRelPath, setFtpRelPath] = useState("/");
  const [ftpEntries, setFtpEntries] = useState<MediaListEntry[]>([]);
  const [ftpBrowseLoading, setFtpBrowseLoading] = useState(false);
  const [ftpBrowseError, setFtpBrowseError] = useState<string | null>(null);
  const [ftpHits, setFtpHits] = useState<FtpSearchHit[]>([]);
  /** FTP multi-select: path → basename */
  const [ftpSelected, setFtpSelected] = useState<Map<string, string>>(() => new Map());
  const [watchingOpen, setWatchingOpen] = useState(false);
  const [watchingCount, setWatchingCount] = useState("1");
  const [watchingFtp, setWatchingFtp] = useState(false);
  const [watchingBusy, setWatchingBusy] = useState(false);
  const [watchingExtras, setWatchingExtras] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem("pctl-anilist-watching-extras");
      if (!raw) return [];
      const parsed = JSON.parse(raw) as unknown;
      return Array.isArray(parsed)
        ? parsed.filter((x): x is string => typeof x === "string" && x.trim().length > 0)
        : [];
    } catch {
      return [];
    }
  });
  const [watchingExtraInput, setWatchingExtraInput] = useState("");

  const copyTimerRef = useRef<number | null>(null);
  const copyStartRef = useRef<{ x: number; y: number; name: string } | null>(null);

  const searching = searchQ.trim().length >= 2;

  /**
   * QtWebEngine (qutebrowser) paints sticky+blur unreliably on long lists.
   * Mobile and Chromium/Firefox get sticky checkbox/menu; Qt still gets full
   * horizontal list scroll, just without position:sticky.
   */
  const isQtWebEngine = useMemo(() => {
    if (typeof navigator === "undefined") return false;
    return /QtWebEngine|qutebrowser|\bQt\/\d/i.test(navigator.userAgent);
  }, []);
  const stickyChrome = !isQtWebEngine;

  const clearCopyTimer = useCallback(() => {
    if (copyTimerRef.current != null) {
      window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = null;
    }
    copyStartRef.current = null;
  }, []);

  const copyName = useCallback(async (name: string) => {
    try {
      await navigator.clipboard.writeText(name);
      toast("Copied to clipboard");
      if (typeof navigator !== "undefined" && "vibrate" in navigator) {
        navigator.vibrate(10);
      }
    } catch {
      toast.error("Could not copy");
    }
  }, []);

  useEffect(() => {
    if (!open) {
      setValue("");
      setRelPath("");
      setEntries([]);
      setBrowseError(null);
      setSelected(new Set());
      setSearchQ("");
      setSearchHits([]);
      setSearchError(null);
      setSearchTruncated(false);
      setSearchMode("local");
      setFtpTab(false);
      setFtpRelPath("/");
      setFtpEntries([]);
      setFtpBrowseError(null);
      setFtpHits([]);
      setFtpSelected(new Map());
      clearCopyTimer();
    }
  }, [open, clearCopyTimer]);

  const loadRoots = useCallback(async () => {
    try {
      const res = await playerctlApi.mediaRoots();
      const list = Array.isArray(res.roots) ? res.roots : [];
      setRoots(list);
      setBrowseAvailable(true);
      if (list.length === 0) {
        setBrowseError("No media directories configured on the server.");
      }
    } catch {
      setBrowseAvailable(false);
      setRoots([]);
      setBrowseError(null);
    }
  }, []);

  const loadList = useCallback(async (root: number, relative: string) => {
    setBrowseLoading(true);
    setBrowseError(null);
    try {
      const res = await playerctlApi.mediaList(root, relative);
      setEntries(Array.isArray(res.entries) ? res.entries : []);
      setRelPath(res.path ?? relative);
    } catch (e) {
      setEntries([]);
      setBrowseError(e instanceof Error ? e.message : "Could not list folder");
    } finally {
      setBrowseLoading(false);
    }
  }, []);

  const loadFtpList = useCallback(async (path: string) => {
    setFtpBrowseLoading(true);
    setFtpBrowseError(null);
    try {
      const res = await playerctlApi.ftpList(path || "/");
      if (!res.ok) {
        setFtpEntries([]);
        setFtpBrowseError(res.message || res.error || "FTP list failed");
        return;
      }
      setFtpEntries(Array.isArray(res.entries) ? res.entries : []);
      setFtpRelPath(res.path || path || "/");
    } catch (e) {
      setFtpEntries([]);
      setFtpBrowseError(e instanceof Error ? e.message : "FTP list failed");
    } finally {
      setFtpBrowseLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    void loadRoots();
  }, [open, loadRoots]);

  useEffect(() => {
    if (!open || !browseAvailable || roots.length === 0 || ftpTab) return;
    void loadList(rootIndex, relPath);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, browseAvailable, roots, rootIndex, ftpTab]);

  useEffect(() => {
    if (!open || !ftpTab || searching) return;
    void loadFtpList(ftpRelPath || "/");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, ftpTab, searching]);

  useEffect(() => {
    if (!open) return;
    const q = searchQ.trim();
    if (q.length < 2) {
      setSearchHits([]);
      setFtpHits([]);
      setSearchError(null);
      setSearchTruncated(false);
      setSearchLoading(false);
      return;
    }
    const seq = ++searchSeq.current;
    setSearchLoading(true);
    setSearchError(null);
    // Drop the other mode's hit list so results never mix across Local/FTP.
    if (searchMode === "ftp") setSearchHits([]);
    else setFtpHits([]);
    const handle = window.setTimeout(() => {
      if (searchMode === "ftp") {
        void playerctlApi
          .ftpSearch(q)
          .then((res) => {
            if (seq !== searchSeq.current) return;
            if (!res.ok) {
              setFtpHits([]);
              setSearchHits([]);
              setSearchError(res.message || res.error || "FTP search unavailable");
              setSearchTruncated(false);
              return;
            }
            setFtpHits(Array.isArray(res.results) ? res.results : []);
            setSearchHits([]);
            setSearchTruncated(Boolean(res.truncated));
          })
          .catch((e) => {
            if (seq !== searchSeq.current) return;
            setFtpHits([]);
            setSearchHits([]);
            setSearchError(e instanceof Error ? e.message : "FTP search failed");
          })
          .finally(() => {
            if (seq !== searchSeq.current) return;
            setSearchLoading(false);
          });
      } else {
        if (!browseAvailable) {
          setSearchLoading(false);
          return;
        }
        void playerctlApi
          .mediaSearch(q)
          .then((res) => {
            if (seq !== searchSeq.current) return;
            setSearchHits(Array.isArray(res.results) ? res.results : []);
            setFtpHits([]);
            setSearchTruncated(Boolean(res.truncated));
          })
          .catch((e) => {
            if (seq !== searchSeq.current) return;
            setSearchHits([]);
            setFtpHits([]);
            setSearchError(e instanceof Error ? e.message : "Search failed");
          })
          .finally(() => {
            if (seq !== searchSeq.current) return;
            setSearchLoading(false);
          });
      }
    }, 220);
    return () => window.clearTimeout(handle);
  }, [open, browseAvailable, searchQ, searchMode]);

  const submitOne = (raw: string): MediaItem | null => {
    const next = raw.trim();
    if (!next) return null;
    return onAdd(next);
  };

  const queueFtpDownload = (path: string, name: string) => {
    void playerctlApi
      .ftpDownload(path)
      .then((res) => {
        if (res?.ok) {
          if (res.status === "done") toast(`Already on disk: ${res.name || name}`);
          else toast(`Downloading ${res.name || name}…`);
        } else {
          toast.error(res?.message || res?.error || "Download failed");
        }
      })
      .catch(() => toast.error("Could not start FTP download"));
  };

  const addFtpHit = (hit: FtpSearchHit): MediaItem | null => {
    const name = (hit.name || hit.path).trim();
    if (!name) return null;
    const item = onAdd(name);
    if (item && hit.path) queueFtpDownload(hit.path, name);
    return item;
  };

  const finishAdd = (
    added: MediaItem[],
    skipped: number,
    queue: boolean,
  ) => {
    if (added.length > 0) {
      if (queue) {
        playNextMany(added.map((i) => i.id));
      }
      const extra =
        skipped > 0 ? ` (${skipped} already in playlist)` : "";
      const verb = queue
        ? queueOrNextLabel === "Queue"
          ? "Queued"
          : "Added next"
        : "Added";
      toast(
        (added.length === 1
          ? `${verb} in Syncplay playlist`
          : `${verb} ${added.length} items`) + extra,
      );
      if (typeof navigator !== "undefined" && "vibrate" in navigator) {
        navigator.vibrate(10);
      }
      setSelected(new Set());
      setFtpSelected(new Map());
      onOpenChange(false);
    } else if (skipped > 0) {
      toast.error(
        skipped === 1
          ? "Already in playlist"
          : `All ${skipped} selected items are already in the playlist`,
      );
    }
  };

  const submitMany = (names: string[], queue = false) => {
    const unique = [...new Set(names.map((n) => n.trim()).filter(Boolean))];
    if (unique.length === 0) return;
    const added: MediaItem[] = [];
    let skipped = 0;
    for (const n of unique) {
      const item = submitOne(n);
      if (item) added.push(item);
      else skipped += 1;
    }
    finishAdd(added, skipped, queue);
  };

  const submitFtpMany = (queue = false) => {
    if (ftpSelected.size === 0) return;
    const added: MediaItem[] = [];
    let skipped = 0;
    for (const [path, name] of ftpSelected) {
      const item = addFtpHit({ name, path, source: "server" });
      if (item) added.push(item);
      else skipped += 1;
    }
    finishAdd(added, skipped, queue);
  };

  const submit = (raw: string) => {
    const next = raw.trim();
    if (!next) return;
    if (submitOne(next)) {
      toast("Added to Syncplay playlist");
      if (typeof navigator !== "undefined" && "vibrate" in navigator) {
        navigator.vibrate(10);
      }
      onOpenChange(false);
    } else {
      toast.error("Already in playlist");
    }
  };

  const segments = relPath ? relPath.split("/").filter(Boolean) : [];

  const goRoot = () => {
    setRelPath("");
    void loadList(rootIndex, "");
  };

  const goCrumb = (index: number) => {
    const next = segments.slice(0, index + 1).join("/");
    setRelPath(next);
    void loadList(rootIndex, next);
  };

  const openDir = (name: string) => {
    const next = relPath ? `${relPath}/${name}` : name;
    setRelPath(next);
    void loadList(rootIndex, next);
  };

  const openFtpDir = (name: string) => {
    const base = ftpRelPath.replace(/\/+$/, "") || "";
    const next = `${base}/${name}`.replace(/\/+/g, "/") || "/";
    setFtpRelPath(next);
    void loadFtpList(next);
  };

  const goFtpRoot = () => {
    setFtpRelPath("/");
    void loadFtpList("/");
  };

  const goFtpCrumb = (index: number) => {
    const segs = ftpRelPath.split("/").filter(Boolean);
    const next = "/" + segs.slice(0, index + 1).join("/");
    setFtpRelPath(next);
    void loadFtpList(next);
  };

  const ftpJoin = (dir: string, name: string) => {
    const base = dir.replace(/\/+$/, "") || "";
    return `${base}/${name}`.replace(/\/+/g, "/") || `/${name}`;
  };

  const toggleSelect = (name: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const onRowPointerDown = (e: React.PointerEvent, name: string) => {
    if (e.button !== 0) return;
    clearCopyTimer();
    copyStartRef.current = { x: e.clientX, y: e.clientY, name };
    copyTimerRef.current = window.setTimeout(() => {
      copyTimerRef.current = null;
      const start = copyStartRef.current;
      copyStartRef.current = null;
      if (start) void copyName(start.name);
    }, COPY_HOLD_MS);
  };

  const onRowPointerMove = (e: React.PointerEvent) => {
    const start = copyStartRef.current;
    if (!start || copyTimerRef.current == null) return;
    if (
      Math.abs(e.clientX - start.x) > COPY_MOVE_CANCEL_PX ||
      Math.abs(e.clientY - start.y) > COPY_MOVE_CANCEL_PX
    ) {
      clearCopyTimer();
    }
  };

  const filesInView = useMemo(() => {
    if (searching && searchMode === "ftp") return ftpHits.map((h) => h.path);
    if (searching) return searchHits.map((h) => h.name);
    if (ftpTab) {
      return ftpEntries
        .filter((e) => e.type === "file")
        .map((e) => ftpJoin(ftpRelPath, e.name));
    }
    return entries.filter((e) => e.type === "file").map((e) => e.name);
  }, [searching, searchMode, ftpHits, searchHits, entries, ftpTab, ftpEntries, ftpRelPath]);

  // While searching, mode alone decides; browse uses the FTP tab flag.
  // (Do not use bare ftpTab during local search — switching Local/FTP used to
  // leave ftpTab true and desync checkboxes vs "N selected" / Add.)
  const ftpSelecting = searching ? searchMode === "ftp" : ftpTab;

  const allVisibleSelected =
    ftpSelecting
      ? filesInView.length > 0 && filesInView.every((p) => ftpSelected.has(p))
      : filesInView.length > 0 && filesInView.every((n) => selected.has(n));

  const toggleSelectAllVisible = () => {
    if (ftpSelecting) {
      setFtpSelected((prev) => {
        const next = new Map(prev);
        if (allVisibleSelected) {
          for (const path of filesInView) next.delete(path);
        } else if (searching && searchMode === "ftp") {
          for (const hit of ftpHits) next.set(hit.path, hit.name);
        } else {
          for (const e of ftpEntries) {
            if (e.type === "file") next.set(ftpJoin(ftpRelPath, e.name), e.name);
          }
        }
        return next;
      });
      return;
    }
    setSelected((prev) => {
      const next = new Set(prev);
      if (allVisibleSelected) {
        for (const n of filesInView) next.delete(n);
      } else {
        for (const n of filesInView) next.add(n);
      }
      return next;
    });
  };

  const rootLabel = (r: string) => r.split(/[/\\]/).filter(Boolean).pop() || r;

  /**
   * Full filenames always horizontal-scroll with the list (min-w-max rows).
   * Sticky checkbox/menu only when not QtWebEngine — avoids qutebrowser flicker.
   */
  const fileRow = (opts: {
    key: string;
    name: string;
    sub?: string;
    /** When set, this is an FTP hit — select by path and download on add. */
    ftpPath?: string;
    ftpSource?: string;
  }) => {
    const isFtp = Boolean(opts.ftpPath);
    const isSel = isFtp
      ? ftpSelected.has(opts.ftpPath!)
      : selected.has(opts.name);
    const query = lookupQueryFromFilename(opts.name);
    const toggle = () => {
      if (isFtp && opts.ftpPath) {
        setFtpSelected((prev) => {
          const next = new Map(prev);
          if (next.has(opts.ftpPath!)) next.delete(opts.ftpPath!);
          else next.set(opts.ftpPath!, opts.name);
          return next;
        });
      } else {
        toggleSelect(opts.name);
      }
    };
    return (
      <li
        key={opts.key}
        className={cn(
          "flex min-w-max items-stretch select-none",
          isSel && "bg-playing/10",
        )}
      >
        <button
          type="button"
          onClick={toggle}
          className={cn(
            "inline-flex w-10 shrink-0 items-center justify-center border-r border-border/40 bg-background",
            stickyChrome && "sticky left-0 z-[2]",
            isSel && "bg-playing/15",
          )}
          aria-label={isSel ? `Deselect ${opts.name}` : `Select ${opts.name}`}
        >
          <span
            className={cn(
              "inline-flex size-5 items-center justify-center rounded border",
              isSel
                ? "border-playing bg-playing text-primary-foreground"
                : "border-border text-transparent",
            )}
            aria-hidden
          >
            <Check className="size-3.5" />
          </span>
        </button>

        <button
          type="button"
          onClick={toggle}
          onPointerDown={(e) => onRowPointerDown(e, opts.name)}
          onPointerMove={onRowPointerMove}
          onPointerUp={clearCopyTimer}
          onPointerCancel={clearCopyTimer}
          onPointerLeave={clearCopyTimer}
          className="flex shrink-0 items-center gap-2 px-2 py-2.5 text-left hover:bg-secondary/60"
        >
          <Film className="size-4 shrink-0 text-muted-foreground" />
          <span className="shrink-0">
            <span className="block whitespace-nowrap font-mono text-sm">{opts.name}</span>
            {opts.sub ? (
              <span className="block whitespace-nowrap text-[10px] text-muted-foreground">
                {opts.sub}
              </span>
            ) : null}
          </span>
        </button>

        <div
          className={cn(
            "flex shrink-0 items-center border-l border-border/40 bg-background",
            stickyChrome && "sticky right-0 z-[2]",
            isSel && "bg-playing/15",
          )}
          onClick={(e) => e.stopPropagation()}
          onPointerDown={(e) => e.stopPropagation()}
        >
          <MediaLinksMenu
            label={opts.name}
            anilistQuery={query}
            anilistUsername={anilistUsername}
            onAddPath={(path) => Boolean(onAdd(path))}
            triggerClassName="inline-flex size-10 items-center justify-center text-muted-foreground hover:bg-secondary hover:text-foreground"
          />
        </div>
      </li>
    );
  };

  const mediaList = useMemo(() => {
    if (ftpTab && !searching) {
      if (ftpBrowseLoading) {
        return (
          <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            Listing FTP…
          </div>
        );
      }
      if (ftpBrowseError) {
        return (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">{ftpBrowseError}</p>
        );
      }
      if (ftpEntries.length === 0) {
        return (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">Empty FTP folder</p>
        );
      }
      return (
        <ul className="flex min-w-max flex-col gap-0.5">
          {ftpEntries.map((entry) =>
            entry.type === "dir" ? (
              <li key={`ftp-dir:${entry.name}`} className="flex min-w-max select-none">
                <button
                  type="button"
                  onClick={() => openFtpDir(entry.name)}
                  className="flex shrink-0 items-center gap-3 px-2 py-2.5 text-left hover:bg-secondary"
                >
                  <Folder className="size-4 shrink-0 text-muted-foreground" />
                  <span className="whitespace-nowrap text-sm">{entry.name}</span>
                  <FolderOpen className="size-3.5 shrink-0 text-muted-foreground opacity-50" />
                </button>
              </li>
            ) : (
              fileRow({
                key: `ftp-file:${ftpRelPath}:${entry.name}`,
                name: entry.name,
                sub: ftpRelPath !== "/" ? ftpRelPath : undefined,
                ftpPath: ftpJoin(ftpRelPath, entry.name),
                ftpSource: "ftp",
              })
            ),
          )}
        </ul>
      );
    }

    if (!browseAvailable && searchMode === "local") {
      return (
        <p className="px-2 py-6 text-center text-xs text-muted-foreground">
          Media browser unavailable — type or paste a filename above.
        </p>
      );
    }

    if (searching) {
      const emptyHits =
        searchMode === "ftp" ? ftpHits.length === 0 : searchHits.length === 0;
      if (searchLoading && emptyHits) {
        return (
          <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            {searchMode === "ftp" ? "FTP search…" : "Searching…"}
          </div>
        );
      }
      if (searchError) {
        return (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">{searchError}</p>
        );
      }
      if (emptyHits) {
        return (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">No matches</p>
        );
      }
      return (
        <ul className="flex min-w-max flex-col gap-0.5">
          {searchMode === "ftp"
            ? ftpHits.map((hit) =>
                fileRow({
                  key: `ftp:${hit.source}:${hit.path}`,
                  name: hit.name,
                  sub: `${hit.source}${hit.path !== hit.name ? " · " + hit.path : ""}`,
                  ftpPath: hit.path,
                  ftpSource: hit.source,
                }),
              )
            : searchHits.map((hit) =>
                fileRow({
                  key: `${hit.root}:${hit.rel}`,
                  name: hit.name,
                  sub:
                    (roots[hit.root] ? rootLabel(roots[hit.root]!) + " / " : "") +
                    (hit.rel.includes("/")
                      ? hit.rel.split("/").slice(0, -1).join("/")
                      : ""),
                }),
              )}
          {searchTruncated ? (
            <li className="px-2 py-2 text-center text-[10px] text-muted-foreground">
              Results truncated — refine your search
            </li>
          ) : null}
        </ul>
      );
    }

    if (browseLoading) {
      return (
        <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin" />
          Loading…
        </div>
      );
    }
    if (browseError) {
      return <p className="px-2 py-6 text-center text-xs text-muted-foreground">{browseError}</p>;
    }
    if (entries.length === 0) {
      return <p className="px-2 py-6 text-center text-xs text-muted-foreground">Empty folder</p>;
    }

    return (
      <ul className="flex min-w-max flex-col gap-0.5">
        {entries.map((entry) =>
          entry.type === "dir" ? (
            <li key={entry.name} className="flex min-w-max select-none">
              <button
                type="button"
                onClick={() => openDir(entry.name)}
                className="flex shrink-0 items-center gap-3 px-2 py-2.5 text-left hover:bg-secondary"
              >
                <Folder className="size-4 shrink-0 text-muted-foreground" />
                <span className="whitespace-nowrap text-sm">{entry.name}</span>
                <FolderOpen className="size-3.5 shrink-0 text-muted-foreground opacity-50" />
              </button>
            </li>
          ) : (
            fileRow({ key: entry.name, name: entry.name })
          ),
        )}
      </ul>
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    browseAvailable,
    browseLoading,
    browseError,
    entries,
    searching,
    searchLoading,
    searchError,
    searchHits,
    searchTruncated,
    selected,
    roots,
    anilistUsername,
    searchMode,
    ftpHits,
    ftpSelected,
    ftpTab,
    ftpRelPath,
    ftpEntries,
    ftpBrowseLoading,
    ftpBrowseError,
    stickyChrome,
  ]);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="bottom" className="flex max-h-[90dvh] flex-col overflow-hidden p-0">
        <div className="shrink-0 px-4 pt-2 pb-3">
          <SheetHeader>
            <SheetTitle className="sr-only">Add files</SheetTitle>
          </SheetHeader>

          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              submit(value);
            }}
          >
            <Input
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder="Filename or URL…"
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              className="font-mono text-sm"
            />
            {anilistLoggedIn ? (
              <Button
                type="button"
                variant="secondary"
                className="inline-flex shrink-0 items-center gap-1.5"
                title="Add next episodes from your AniList watching list"
                disabled={watchingBusy}
                onClick={() => setWatchingOpen(true)}
              >
                {watchingBusy ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <>
                    <AniListIcon className="size-3.5 shrink-0" />
                    Add
                  </>
                )}
              </Button>
            ) : null}
            <Button type="submit" className="shrink-0">
              Add
            </Button>
          </form>
        </div>

        <div className="flex min-h-0 flex-1 flex-col border-t border-border">
          <div className="shrink-0 px-3 pt-2 pb-1">
            <div className="relative">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="Search all media folders…"
                autoComplete="off"
                autoCapitalize="off"
                spellCheck={false}
                className="h-9 pr-9 pl-9 text-sm"
              />
              {searchQ ? (
                <button
                  type="button"
                  className="absolute top-1/2 right-1.5 inline-flex size-7 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground hover:bg-secondary"
                  aria-label="Clear search"
                  onClick={() => setSearchQ("")}
                >
                  <X className="size-3.5" />
                </button>
              ) : null}
            </div>
          </div>

          {!searching ? (
            <>
              <div className="flex shrink-0 items-center gap-2 overflow-x-auto px-3 py-2">
                <p className="shrink-0 text-[10px] font-medium tracking-widest text-muted-foreground uppercase">
                  Browse
                </p>
                {roots.map((r, i) => (
                  <button
                    key={r + i}
                    type="button"
                    onClick={() => {
                      setFtpTab(false);
                      setSearchMode("local");
                      setFtpSelected(new Map());
                      setRootIndex(i);
                      setRelPath("");
                    }}
                    className={cn(
                      "shrink-0 rounded-full px-2.5 py-1 text-xs",
                      !ftpTab && i === rootIndex
                        ? "bg-secondary font-medium"
                        : "text-muted-foreground",
                    )}
                    title={r}
                  >
                    {rootLabel(r)}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => {
                    setFtpTab(true);
                    setSearchMode("ftp");
                    setRelPath("");
                    setEntries([]);
                    setFtpRelPath("/");
                    setSelected(new Set());
                    setFtpSelected(new Map());
                  }}
                  className={cn(
                    "shrink-0 rounded-full px-2.5 py-1 text-xs",
                    ftpTab ? "bg-secondary font-medium" : "text-muted-foreground",
                  )}
                  title="Browse FTP (one folder at a time); search uses search catalog"
                >
                  FTP
                </button>
              </div>

              <div className="flex shrink-0 items-center gap-0.5 overflow-x-auto px-2 pb-2 text-xs">
                <button
                  type="button"
                  onClick={ftpTab ? goFtpRoot : goRoot}
                  className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary"
                  aria-label={ftpTab ? "FTP root" : "Media root"}
                >
                  <Home className="size-3.5" />
                </button>
                {(ftpTab
                  ? ftpRelPath.split("/").filter(Boolean)
                  : segments
                ).map((seg, i) => (
                  <span key={i} className="flex items-center gap-0.5">
                    <ChevronRight className="size-3 text-muted-foreground" />
                    <button
                      type="button"
                      onClick={() => (ftpTab ? goFtpCrumb(i) : goCrumb(i))}
                      className="max-w-[8rem] truncate rounded-md px-1.5 py-1 hover:bg-secondary"
                    >
                      {seg}
                    </button>
                  </span>
                ))}
              </div>
            </>
          ) : (
            <div className="flex shrink-0 items-center justify-between gap-2 px-3 py-2">
              <p className="text-xs text-muted-foreground">
                {searchLoading
                  ? "Searching…"
                  : `${searchHits.length} result${searchHits.length === 1 ? "" : "s"}`}
                {searchTruncated ? " (truncated)" : ""}
              </p>
            </div>
          )}

          {filesInView.length > 0 ? (
            <div className="flex shrink-0 items-center justify-between gap-2 px-3 pb-1">
              <button
                type="button"
                onClick={toggleSelectAllVisible}
                className="text-xs font-medium text-muted-foreground hover:text-foreground"
              >
                {allVisibleSelected ? "Deselect all" : "Select all"}
              </button>
              {(ftpSelecting ? ftpSelected.size : selected.size) > 0 ? (
                <span className="font-mono text-xs tabular-nums text-muted-foreground">
                  {ftpSelecting ? ftpSelected.size : selected.size} selected
                </span>
              ) : null}
            </div>
          ) : null}

          {/* Whole list scrolls horizontally so long names stay readable; checkbox sticks left. */}
          <div className="min-h-0 flex-1 overflow-x-auto overflow-y-auto overscroll-contain px-0 pb-4 select-none">
            {mediaList}
          </div>

          {searching ? (
            <div className="shrink-0 border-t border-border px-3 py-2">
              <Button
                type="button"
                variant="secondary"
                className="w-full"
                onClick={() => {
                  const next = searchMode === "ftp" ? "local" : "ftp";
                  setSearchMode(next);
                  // Drop the other mode's selection — paths/names are not comparable.
                  if (next === "ftp") {
                    setFtpTab(true);
                    setSelected(new Set());
                    setSearchHits([]);
                  } else {
                    setFtpTab(false);
                    setFtpSelected(new Map());
                    setFtpHits([]);
                  }
                }}
              >
                {searchMode === "ftp" ? "Local search" : "FTP search"}
              </Button>
            </div>
          ) : null}

          {ftpSelecting && ftpSelected.size > 0 ? (
            <div className="shrink-0 border-t border-border bg-background/95 px-3 py-2.5 backdrop-blur">
              <div className="flex gap-2">
                <Button
                  type="button"
                  className="min-w-0 flex-1"
                  onClick={() => submitFtpMany(false)}
                >
                  Add {ftpSelected.size}
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  className="min-w-0 flex-1"
                  onClick={() => submitFtpMany(true)}
                >
                  {`Add & ${queueOrNextLabel}`}
                </Button>
              </div>
            </div>
          ) : null}

          {!ftpSelecting && selected.size > 0 ? (
            <div className="shrink-0 border-t border-border bg-background/95 px-3 py-2.5 backdrop-blur">
              <div className="flex gap-2">
                <Button
                  type="button"
                  className="min-w-0 flex-1"
                  onClick={() => submitMany([...selected], false)}
                >
                  Add {selected.size}
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  className="min-w-0 flex-1"
                  onClick={() => submitMany([...selected], true)}
                >
                  {`Add & ${queueOrNextLabel}`}
                </Button>
              </div>
            </div>
          ) : null}
        </div>
      
      {watchingOpen ? (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4">
          <div
            className="w-full max-w-sm rounded-xl border border-border bg-background p-4 shadow-lg"
            role="dialog"
            aria-label="Add from AniList watching"
          >
            <p className="text-sm font-medium">Add from watching</p>
            <p className="mt-1 text-xs text-muted-foreground">
              Next episodes use <span className="font-medium text-foreground">your</span> list
              progress. Extra usernames only keep shows that appear on every watching list.
            </p>
            <label className="mt-3 flex flex-col gap-1 text-xs">
              <span className="text-muted-foreground">Episodes per show</span>
              <Input
                type="number"
                min={1}
                max={20}
                value={watchingCount}
                onChange={(e) => setWatchingCount(e.target.value)}
                className="h-9"
              />
            </label>
            <div className="mt-3 space-y-1.5">
              <p className="text-xs text-muted-foreground">Also require these users (watching)</p>
              {watchingExtras.length > 0 ? (
                <ul className="flex flex-wrap gap-1.5">
                  {watchingExtras.map((u) => (
                    <li
                      key={u}
                      className="inline-flex items-center gap-1 rounded-full border border-border bg-secondary/40 px-2 py-0.5 text-xs"
                    >
                      {u}
                      <button
                        type="button"
                        className="text-muted-foreground hover:text-foreground"
                        aria-label={`Remove ${u}`}
                        onClick={() => {
                          setWatchingExtras((prev) => {
                            const next = prev.filter((x) => x !== u);
                            try {
                              localStorage.setItem(
                                "pctl-anilist-watching-extras",
                                JSON.stringify(next),
                              );
                            } catch {
                              /* ignore */
                            }
                            return next;
                          });
                        }}
                      >
                        <X className="size-3" />
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}
              <form
                className="flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  const name = watchingExtraInput.trim();
                  if (!name) return;
                  setWatchingExtras((prev) => {
                    if (prev.some((x) => x.toLowerCase() === name.toLowerCase())) return prev;
                    const next = [...prev, name];
                    try {
                      localStorage.setItem(
                        "pctl-anilist-watching-extras",
                        JSON.stringify(next),
                      );
                    } catch {
                      /* ignore */
                    }
                    return next;
                  });
                  setWatchingExtraInput("");
                }}
              >
                <Input
                  value={watchingExtraInput}
                  onChange={(e) => setWatchingExtraInput(e.target.value)}
                  placeholder="AniList username"
                  className="h-9 text-sm"
                  autoComplete="off"
                />
                <Button type="submit" variant="secondary" size="sm" className="shrink-0">
                  Add user
                </Button>
              </form>
            </div>
            <label className="mt-3 flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={watchingFtp}
                onChange={(e) => setWatchingFtp(e.target.checked)}
                className="size-4 rounded border-border"
              />
              Also search FTP (download + add)
            </label>
            <div className="mt-4 flex justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={watchingBusy}
                onClick={() => setWatchingOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                size="sm"
                disabled={watchingBusy}
                onClick={() => {
                  void (async () => {
                    const n = Math.max(1, Math.min(20, Number(watchingCount) || 1));
                    const user = anilistUsername.trim();
                    if (!user) {
                      toast.error("Set an AniList username in settings first");
                      return;
                    }
                    setWatchingBusy(true);
                    try {
                      const res = await playerctlApi.anilistWatchingNext({
                        username: user,
                        count: n,
                        includeFtp: watchingFtp,
                        extraUsernames: watchingExtras,
                      });
                      if (!res.ok) {
                        toast.error(res.message || res.error || "AniList request failed");
                        return;
                      }
                      let added = 0;
                      for (const row of res.added || []) {
                        if (row.path && onAdd(row.path)) added += 1;
                      }
                      const ftpN = res.ftpStarted?.length ?? 0;
                      const skipN = res.skipped?.length ?? 0;
                      toast.success(
                        `Added ${added} file${added === 1 ? "" : "s"}` +
                          (ftpN ? ` · ${ftpN} FTP download${ftpN === 1 ? "" : "s"}` : "") +
                          (skipN ? ` · ${skipN} skipped` : ""),
                      );
                      setWatchingOpen(false);
                      if (added > 0) onOpenChange(false);
                    } catch (e) {
                      toast.error(
                        e instanceof Error ? e.message : "Could not add from watching",
                      );
                    } finally {
                      setWatchingBusy(false);
                    }
                  })();
                }}
              >
                {watchingBusy ? "Working…" : "Add"}
              </Button>
            </div>
          </div>
        </div>
      ) : null}
</SheetContent>
    </Sheet>
  );
}
