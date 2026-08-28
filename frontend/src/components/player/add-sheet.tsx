import { useCallback, useEffect, useState } from "react";
import {
  ChevronRight,
  ClipboardPaste,
  Folder,
  FolderOpen,
  Film,
  Home,
  Loader2,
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
import { playerctlApi, type MediaListEntry } from "@/lib/player/api";
import { cn } from "@/lib/utils";

const CLIPBOARD_MS = 2500;

function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const t = window.setTimeout(() => reject(new Error("timeout")), ms);
    promise.then(
      (v) => {
        window.clearTimeout(t);
        resolve(v);
      },
      (e) => {
        window.clearTimeout(t);
        reject(e);
      },
    );
  });
}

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

  useEffect(() => {
    if (!open) {
      setValue("");
      setPasting(false);
      setRelPath("");
      setEntries([]);
      setBrowseError(null);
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
    // only re-fetch when root changes; navigation updates relPath explicitly
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, browseAvailable, roots, rootIndex]);

  const submit = (raw: string) => {
    const next = raw.trim();
    if (!next) return;
    const ok = onAdd(next);
    if (ok) {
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
        toast.error("Clipboard API unavailable — paste with the keyboard into the field");
        return;
      }
      // Desktop Chromium can hang forever on the permission prompt; bound it.
      const text = await withTimeout(navigator.clipboard.readText(), CLIPBOARD_MS);
      if (!text.trim()) {
        toast.error("Clipboard is empty");
        return;
      }
      setValue(text.trim());
      toast("Pasted");
    } catch (e) {
      const msg =
        e instanceof Error && e.message === "timeout"
          ? "Clipboard timed out — paste with Ctrl+V / ⌘V into the field"
          : "Clipboard blocked — paste with the keyboard into the field";
      toast.error(msg);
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

  const pickEntry = (entry: MediaListEntry) => {
    // Syncplay shared playlist entries are filenames only — it searches
    // mediaSearchDirectories (and subfolders) by basename.
    submit(entry.name);
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="bottom" className="flex max-h-[90dvh] flex-col overflow-hidden p-0">
        <div className="shrink-0 px-4 pt-2 pb-3">
          <SheetHeader>
            <SheetTitle>Add to Syncplay</SheetTitle>
            <SheetDescription>
              Type or paste a filename, or browse Syncplay media directories (playlist stores the filename only).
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

        {/* Media browser */}
        <div className="flex min-h-0 flex-1 flex-col border-t border-border">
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
                    {r.split(/[/\\]/).filter(Boolean).pop() || r}
                  </button>
                ))
              : null}
          </div>

          {/* Breadcrumb */}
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

          <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-4">
            {!browseAvailable ? (
              <p className="px-2 py-6 text-center text-xs text-muted-foreground">
                Media browser needs the backend routes from{" "}
                <code className="font-mono">media_browser.py</code> (see project docs). You can
                still type or paste paths above.
              </p>
            ) : browseLoading ? (
              <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
                <Loader2 className="size-4 animate-spin" />
                Loading…
              </div>
            ) : browseError ? (
              <p className="px-2 py-6 text-center text-xs text-muted-foreground">{browseError}</p>
            ) : entries.length === 0 ? (
              <p className="px-2 py-6 text-center text-xs text-muted-foreground">Empty folder</p>
            ) : (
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
                        onClick={() => pickEntry(entry)}
                        className="flex w-full items-center gap-3 rounded-xl px-2 py-2.5 text-left hover:bg-secondary"
                      >
                        <Film className="size-4 shrink-0 text-muted-foreground" />
                        <span className="min-w-0 flex-1 truncate font-mono text-sm">
                          {entry.name}
                        </span>
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
}
