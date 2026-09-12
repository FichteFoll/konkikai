import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronRight,
  ClipboardPaste,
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
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  playerctlApi,
  type MediaListEntry,
  type MediaSearchHit,
} from "@/lib/player/api";
import { cn } from "@/lib/utils";

export function AddSheet({
  open,
  onOpenChange,
  onAdd,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAdd: (value: string) => boolean;
}) {
  const [value, setValue] = useState("");
  const [pasting, setPasting] = useState(false);

  const [roots, setRoots] = useState<string[]>([]);
  const [rootIndex, setRootIndex] = useState(0);
  const [relPath, setRelPath] = useState("");
  const [entries, setEntries] = useState<MediaListEntry[]>([]);
  const [browseLoading, setBrowseLoading] = useState(false);
  const [browseError, setBrowseError] = useState<string | null>(null);
  const [browseAvailable, setBrowseAvailable] = useState(true);

  /** Selected basenames (Syncplay playlist stores filename only). */
  const [selected, setSelected] = useState<Set<string>>(() => new Set());

  const [searchQ, setSearchQ] = useState("");
  const [searchHits, setSearchHits] = useState<MediaSearchHit[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [searchTruncated, setSearchTruncated] = useState(false);
  const searchSeq = useRef(0);

  const searching = searchQ.trim().length >= 2;

  useEffect(() => {
    if (!open) {
      setValue("");
      setPasting(false);
      setRelPath("");
      setEntries([]);
      setBrowseError(null);
      setSelected(new Set());
      setSearchQ("");
      setSearchHits([]);
      setSearchError(null);
      setSearchTruncated(false);
    }
  }, [open]);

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

  useEffect(() => {
    if (!open) return;
    void loadRoots();
  }, [open, loadRoots]);

  useEffect(() => {
    if (!open || !browseAvailable || roots.length === 0) return;
    void loadList(rootIndex, relPath);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, browseAvailable, roots, rootIndex]);

  // Debounced cross-root search
  useEffect(() => {
    if (!open || !browseAvailable) return;
    const q = searchQ.trim();
    if (q.length < 2) {
      setSearchHits([]);
      setSearchError(null);
      setSearchTruncated(false);
      setSearchLoading(false);
      return;
    }
    const seq = ++searchSeq.current;
    setSearchLoading(true);
    setSearchError(null);
    const t = window.setTimeout(() => {
      void playerctlApi
        .mediaSearch(q)
        .then((res) => {
          if (seq !== searchSeq.current) return;
          setSearchHits(Array.isArray(res.results) ? res.results : []);
          setSearchTruncated(Boolean(res.truncated));
        })
        .catch((e) => {
          if (seq !== searchSeq.current) return;
          setSearchHits([]);
          setSearchError(e instanceof Error ? e.message : "Search failed");
        })
        .finally(() => {
          if (seq !== searchSeq.current) return;
          setSearchLoading(false);
        });
    }, 220);
    return () => window.clearTimeout(t);
  }, [open, browseAvailable, searchQ]);

  const submitOne = (raw: string): boolean => {
    const next = raw.trim();
    if (!next) return false;
    return onAdd(next);
  };

  const submitMany = (names: string[]) => {
    const unique = [...new Set(names.map((n) => n.trim()).filter(Boolean))];
    if (unique.length === 0) return;
    let ok = 0;
    for (const n of unique) {
      if (submitOne(n)) ok += 1;
    }
    if (ok > 0) {
      toast(ok === 1 ? "Added to Syncplay playlist" : `Added ${ok} items`);
      if (typeof navigator !== "undefined" && "vibrate" in navigator) {
        navigator.vibrate(10);
      }
      setSelected(new Set());
      onOpenChange(false);
    }
  };

  const submit = (raw: string) => {
    if (submitOne(raw)) {
      toast("Added to Syncplay playlist");
      if (typeof navigator !== "undefined" && "vibrate" in navigator) {
        navigator.vibrate(10);
      }
      onOpenChange(false);
    }
  };

  const paste = async () => {
    if (pasting) return;
    setPasting(true);
    try {
      if (!navigator.clipboard?.readText) {
        toast.error("Clipboard unavailable — paste with the keyboard into the field");
        return;
      }
      const text = await navigator.clipboard.readText();
      if (!text.trim()) {
        toast.error("Clipboard is empty");
        return;
      }
      setValue(text.trim());
      toast("Pasted");
    } catch {
      toast.error("Clipboard blocked — paste with the keyboard into the field");
    } finally {
      setPasting(false);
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

  const toggleSelect = (name: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const filesInView = useMemo(() => {
    if (searching) return searchHits.map((h) => h.name);
    return entries.filter((e) => e.type === "file").map((e) => e.name);
  }, [searching, searchHits, entries]);

  const allVisibleSelected =
    filesInView.length > 0 && filesInView.every((n) => selected.has(n));

  const toggleSelectAllVisible = () => {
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

  const mediaList = useMemo(() => {
    if (!browseAvailable) {
      return (
        <p className="px-2 py-6 text-center text-xs text-muted-foreground">
          Media browser needs the backend routes from{" "}
          <code className="font-mono">media_browser.py</code>. You can still type or paste
          paths above.
        </p>
      );
    }

    if (searching) {
      if (searchLoading && searchHits.length === 0) {
        return (
          <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            Searching…
          </div>
        );
      }
      if (searchError) {
        return (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">{searchError}</p>
        );
      }
      if (searchHits.length === 0) {
        return (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">No matches</p>
        );
      }
      return (
        <ul className="flex flex-col gap-0.5">
          {searchHits.map((hit) => {
            const isSel = selected.has(hit.name);
            return (
              <li key={`${hit.root}:${hit.rel}`}>
                <button
                  type="button"
                  onClick={() => toggleSelect(hit.name)}
                  className={cn(
                    "flex w-full items-center gap-3 rounded-xl px-2 py-2.5 text-left hover:bg-secondary",
                    isSel && "bg-playing/10 ring-1 ring-inset ring-playing/40",
                  )}
                >
                  <span
                    className={cn(
                      "inline-flex size-5 shrink-0 items-center justify-center rounded border",
                      isSel
                        ? "border-playing bg-playing text-primary-foreground"
                        : "border-border text-transparent",
                    )}
                    aria-hidden
                  >
                    <Check className="size-3.5" />
                  </span>
                  <Film className="size-4 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-mono text-sm">{hit.name}</span>
                    <span className="block truncate text-[10px] text-muted-foreground">
                      {roots[hit.root] ? rootLabel(roots[hit.root]!) + " / " : ""}
                      {hit.rel.includes("/")
                        ? hit.rel.split("/").slice(0, -1).join("/")
                        : ""}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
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
      <ul className="flex flex-col gap-0.5">
        {entries.map((entry) => (
          <li key={entry.name}>
            {entry.type === "dir" ? (
              <button
                type="button"
                onClick={() => openDir(entry.name)}
                className="flex w-full items-center gap-3 rounded-xl px-2 py-2.5 text-left hover:bg-secondary"
              >
                <Folder className="size-4 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1 truncate text-sm">{entry.name}</span>
                <FolderOpen className="size-3.5 shrink-0 text-muted-foreground opacity-50" />
              </button>
            ) : (
              <button
                type="button"
                onClick={() => toggleSelect(entry.name)}
                className={cn(
                  "flex w-full items-center gap-3 rounded-xl px-2 py-2.5 text-left hover:bg-secondary",
                  selected.has(entry.name) &&
                    "bg-playing/10 ring-1 ring-inset ring-playing/40",
                )}
              >
                <span
                  className={cn(
                    "inline-flex size-5 shrink-0 items-center justify-center rounded border",
                    selected.has(entry.name)
                      ? "border-playing bg-playing text-primary-foreground"
                      : "border-border text-transparent",
                  )}
                  aria-hidden
                >
                  <Check className="size-3.5" />
                </span>
                <Film className="size-4 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1 truncate font-mono text-sm">{entry.name}</span>
              </button>
            )}
          </li>
        ))}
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
  ]);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="bottom" className="flex max-h-[90dvh] flex-col overflow-hidden p-0">
        <div className="shrink-0 px-4 pt-2 pb-3">
          <SheetHeader>
            <SheetTitle>Add to Syncplay</SheetTitle>
            <SheetDescription>
              Type or paste a filename, search all media folders, or browse and multi-select.
            </SheetDescription>
          </SheetHeader>

          <form
            className="mt-4 flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              submit(value);
            }}
          >
            <Input
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder="Show Name S01E01.mkv"
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              className="font-mono text-sm"
            />
            <Button
              type="button"
              variant="secondary"
              size="icon"
              aria-label="Paste from clipboard"
              title="Paste from clipboard"
              disabled={pasting}
              onClick={() => void paste()}
            >
              {pasting ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <ClipboardPaste className="size-4" />
              )}
            </Button>
          </form>

          <Button type="button" className="mt-3 w-full" onClick={() => submit(value)}>
            Add
          </Button>
        </div>

        <div className="flex min-h-0 flex-1 flex-col border-t border-border">
          {/* Search all roots */}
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
                {roots.length > 1
                  ? roots.map((r, i) => (
                      <button
                        key={r + i}
                        type="button"
                        onClick={() => {
                          setRootIndex(i);
                          setRelPath("");
                        }}
                        className={cn(
                          "shrink-0 rounded-full px-2.5 py-1 text-xs",
                          i === rootIndex ? "bg-secondary font-medium" : "text-muted-foreground",
                        )}
                        title={r}
                      >
                        {rootLabel(r)}
                      </button>
                    ))
                  : null}
              </div>

              <div className="flex shrink-0 items-center gap-0.5 overflow-x-auto px-2 pb-2 text-xs">
                <button
                  type="button"
                  onClick={goRoot}
                  className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary"
                  aria-label="Media root"
                >
                  <Home className="size-3.5" />
                </button>
                {segments.map((seg, i) => (
                  <span key={i} className="flex items-center gap-0.5">
                    <ChevronRight className="size-3 text-muted-foreground" />
                    <button
                      type="button"
                      onClick={() => goCrumb(i)}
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
                {searchLoading ? "Searching…" : `${searchHits.length} result${searchHits.length === 1 ? "" : "s"}`}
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
              {selected.size > 0 ? (
                <span className="font-mono text-xs tabular-nums text-muted-foreground">
                  {selected.size} selected
                </span>
              ) : null}
            </div>
          ) : null}

          <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-4">{mediaList}</div>

          {selected.size > 0 ? (
            <div className="shrink-0 border-t border-border bg-background/95 px-3 py-2.5 backdrop-blur">
              <Button
                type="button"
                className="w-full"
                onClick={() => submitMany([...selected])}
              >
                Add {selected.size} selected
              </Button>
            </div>
          ) : null}
        </div>
      </SheetContent>
    </Sheet>
  );
}
