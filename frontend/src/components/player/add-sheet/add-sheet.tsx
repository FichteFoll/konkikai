import { useMemo, useState } from "react";
import { Search, X } from "lucide-react";
import { toast } from "sonner";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { AddFromWatchingDialog } from "@/components/player/add-sheet/add-from-watching-dialog";
import { BrowseBar } from "@/components/player/add-sheet/browse-bar";
import { MediaDirRow, MediaFileRow, MediaList } from "@/components/player/add-sheet/media-list";
import { SelectionBar } from "@/components/player/add-sheet/selection-bar";
import { joinFtpPath, useFtpBrowser } from "@/components/player/add-sheet/use-ftp-browser";
import { rootLabel, useMediaBrowser } from "@/components/player/add-sheet/use-media-browser";
import { useMediaSearch, type SearchMode } from "@/components/player/add-sheet/use-media-search";
import { useFileSelection } from "@/components/player/add-sheet/use-file-selection";
import { AniListIcon } from "@/components/player/media-links-menu";
import { playerctlApi } from "@/lib/player/api";
import { vibrate } from "@/lib/player/feedback";
import { isQueueActionForAppended } from "@/lib/player/playlist-markers";
import { usePlayerStore } from "@/lib/player/store";
import type { MediaItem } from "@/lib/player/types";

type AddSheetProps = {
  onOpenChange: (open: boolean) => void;
  onAdd: (value: string) => MediaItem | null;
  anilistUsername?: string;
  anilistLoggedIn?: boolean;
};

export function AddSheet({ open, ...props }: AddSheetProps & { open: boolean }) {
  return (
    <Sheet open={open} onOpenChange={props.onOpenChange}>
      <SheetContent side="bottom" className="flex max-h-[90dvh] flex-col overflow-hidden p-0">
        {/* Mounted only while open, so every open starts from a clean state. */}
        <AddSheetBody {...props} />
      </SheetContent>
    </Sheet>
  );
}

function queueFtpDownload(path: string, name: string) {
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
}

function AddSheetBody({
  onOpenChange,
  onAdd,
  anilistUsername = "",
  anilistLoggedIn = false,
}: AddSheetProps) {
  const playNextMany = usePlayerStore((s) => s.playNextMany);
  const playlistPaths = usePlayerStore((s) => s.playlistPaths);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const queueOrNextLabel = isQueueActionForAppended(playlistPaths, currentIndex) ? "Queue" : "Next";

  const [value, setValue] = useState("");
  const [watchingOpen, setWatchingOpen] = useState(false);
  const [searchMode, setSearchMode] = useState<SearchMode>("local");
  /** Pseudo-root tab for FTP browsing. */
  const [ftpTab, setFtpTab] = useState(false);
  const selection = useFileSelection();

  const browser = useMediaBrowser(!ftpTab);
  const search = useMediaSearch(searchMode, browser.available);
  const ftp = useFtpBrowser(ftpTab && !search.searching);
  const { searching } = search;

  const close = () => onOpenChange(false);
  const addPath = (path: string) => Boolean(onAdd(path));

  const finishAdd = (added: MediaItem[], skipped: number, queue: boolean) => {
    if (added.length > 0) {
      if (queue) playNextMany(added.map((i) => i.id));
      const extra = skipped > 0 ? ` (${skipped} already in playlist)` : "";
      const verb = queue ? (queueOrNextLabel === "Queue" ? "Queued" : "Added next") : "Added";
      toast(
        (added.length === 1 ? `${verb} in Syncplay playlist` : `${verb} ${added.length} items`) +
          extra,
      );
      vibrate(10);
      close();
    } else if (skipped > 0) {
      toast.error(
        skipped === 1
          ? "Already in playlist"
          : `All ${skipped} selected items are already in the playlist`,
      );
    }
  };

  /** Adds each entry, downloading FTP files as well; `null` paths are local. */
  const addMany = (entries: [name: string, ftpPath: string | null][], queue: boolean) => {
    const added: MediaItem[] = [];
    let skipped = 0;
    for (const [name, ftpPath] of entries) {
      const item = onAdd(name);
      if (!item) {
        skipped += 1;
        continue;
      }
      added.push(item);
      if (ftpPath) queueFtpDownload(ftpPath, name);
    }
    finishAdd(added, skipped, queue);
  };

  const addSelected = (queue: boolean) => {
    if (ftpSelecting) {
      addMany(
        [...selection.ftp].map(([path, name]) => [(name || path).trim(), path]),
        queue,
      );
      return;
    }
    const names = [...new Set([...selection.local].map((n) => n.trim()).filter(Boolean))];
    addMany(
      names.map((n) => [n, null]),
      queue,
    );
  };

  const submit = (raw: string) => {
    const next = raw.trim();
    if (!next) return;
    if (onAdd(next)) {
      toast("Added to Syncplay playlist");
      vibrate(10);
      close();
    } else {
      toast.error("Already in playlist");
    }
  };

  /** Visible files as FTP path → name, or local name → name. */
  const filesInView = useMemo((): Map<string, string> => {
    if (searching && searchMode === "ftp") {
      return new Map(search.ftpHits.map((h) => [h.path, h.name]));
    }
    if (searching) return new Map(search.hits.map((h) => [h.name, h.name]));
    const files = (ftpTab ? ftp.entries : browser.entries).filter((e) => e.type === "file");
    if (ftpTab) return new Map(files.map((e) => [joinFtpPath(ftp.path, e.name), e.name]));
    return new Map(files.map((e) => [e.name, e.name]));
  }, [
    searching,
    searchMode,
    search.ftpHits,
    search.hits,
    ftpTab,
    ftp.entries,
    ftp.path,
    browser.entries,
  ]);

  // While searching, mode alone decides; browse uses the FTP tab flag.
  // (Do not use bare ftpTab during local search — switching Local/FTP used to
  // leave ftpTab true and desync checkboxes vs "N selected" / Add.)
  const ftpSelecting = searching ? searchMode === "ftp" : ftpTab;
  const selectedCount = ftpSelecting ? selection.ftp.size : selection.local.size;
  const allVisibleSelected =
    filesInView.size > 0 &&
    [...filesInView.keys()].every((key) =>
      ftpSelecting ? selection.ftp.has(key) : selection.local.has(key),
    );

  const selectRoot = (index: number) => {
    setFtpTab(false);
    setSearchMode("local");
    selection.clearFtp();
    browser.selectRoot(index);
  };

  const selectFtp = () => {
    setFtpTab(true);
    setSearchMode("ftp");
    browser.clear();
    ftp.reset();
    selection.clearLocal();
    selection.clearFtp();
  };

  const toggleSearchMode = () => {
    const next = searchMode === "ftp" ? "local" : "ftp";
    setSearchMode(next);
    // Drop the other mode's selection — paths/names are not comparable.
    setFtpTab(next === "ftp");
    if (next === "ftp") selection.clearLocal();
    else selection.clearFtp();
  };

  const fileRow = (key: string, name: string, sub: string | undefined, ftpPath?: string) => (
    <MediaFileRow
      key={key}
      name={name}
      sub={sub}
      selected={ftpPath ? selection.ftp.has(ftpPath) : selection.local.has(name)}
      onToggle={() => (ftpPath ? selection.toggleFtp(ftpPath, name) : selection.toggleLocal(name))}
      anilistUsername={anilistUsername}
      onAddPath={addPath}
    />
  );

  const renderList = () => {
    if (ftpTab && !searching) {
      return (
        <MediaList
          loadingLabel={ftp.loading ? "Listing FTP…" : null}
          error={ftp.error}
          emptyLabel="Empty FTP folder"
          empty={ftp.entries.length === 0}
        >
          {ftp.entries.map((entry) =>
            entry.type === "dir" ? (
              <MediaDirRow
                key={`ftp-dir:${entry.name}`}
                name={entry.name}
                onOpen={() => ftp.openDir(entry.name)}
              />
            ) : (
              fileRow(
                `ftp-file:${ftp.path}:${entry.name}`,
                entry.name,
                ftp.path !== "/" ? ftp.path : undefined,
                joinFtpPath(ftp.path, entry.name),
              )
            ),
          )}
        </MediaList>
      );
    }

    if (!browser.available && searchMode === "local") {
      return (
        <p className="px-2 py-6 text-center text-xs text-muted-foreground">
          Media browser unavailable — type or paste a filename above.
        </p>
      );
    }

    if (searching) {
      const empty = searchMode === "ftp" ? search.ftpHits.length === 0 : search.hits.length === 0;
      return (
        <MediaList
          loadingLabel={
            search.loading && empty ? (searchMode === "ftp" ? "FTP search…" : "Searching…") : null
          }
          error={search.error}
          emptyLabel="No matches"
          empty={empty}
        >
          {searchMode === "ftp"
            ? search.ftpHits.map((hit) =>
                fileRow(
                  `ftp:${hit.source}:${hit.path}`,
                  hit.name,
                  `${hit.source}${hit.path !== hit.name ? " · " + hit.path : ""}`,
                  hit.path,
                ),
              )
            : search.hits.map((hit) =>
                fileRow(
                  `${hit.root}:${hit.rel}`,
                  hit.name,
                  (browser.roots[hit.root] ? rootLabel(browser.roots[hit.root]!) + " / " : "") +
                    (hit.rel.includes("/") ? hit.rel.split("/").slice(0, -1).join("/") : ""),
                ),
              )}
          {search.truncated ? (
            <li className="px-2 py-2 text-center text-[10px] text-muted-foreground">
              Results truncated — refine your search
            </li>
          ) : null}
        </MediaList>
      );
    }

    return (
      <MediaList
        loadingLabel={browser.loading ? "Loading…" : null}
        error={browser.error}
        emptyLabel="Empty folder"
        empty={browser.entries.length === 0}
      >
        {browser.entries.map((entry) =>
          entry.type === "dir" ? (
            <MediaDirRow
              key={entry.name}
              name={entry.name}
              onOpen={() => browser.openDir(entry.name)}
            />
          ) : (
            fileRow(entry.name, entry.name, undefined)
          ),
        )}
      </MediaList>
    );
  };

  return (
    <>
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
              onClick={() => setWatchingOpen(true)}
            >
              <AniListIcon className="size-3.5 shrink-0" />
              Add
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
              value={search.query}
              onChange={(e) => search.setQuery(e.target.value)}
              placeholder="Search all media directories…"
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              className="h-9 pr-9 pl-9 text-sm"
            />
            {search.query ? (
              <button
                type="button"
                className="absolute top-1/2 right-1.5 inline-flex size-7 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground hover:bg-secondary"
                aria-label="Clear search"
                onClick={() => search.setQuery("")}
              >
                <X className="size-3.5" />
              </button>
            ) : null}
          </div>
        </div>

        {!searching ? (
          <BrowseBar
            roots={browser.roots}
            rootIndex={browser.rootIndex}
            ftpTab={ftpTab}
            segments={ftpTab ? ftp.segments : browser.segments}
            onSelectRoot={selectRoot}
            onSelectFtp={selectFtp}
            onHome={ftpTab ? ftp.goRoot : browser.goRoot}
            onCrumb={ftpTab ? ftp.goCrumb : browser.goCrumb}
          />
        ) : (
          <div className="flex shrink-0 items-center justify-between gap-2 px-3 py-2">
            <p className="text-xs text-muted-foreground">
              {search.loading
                ? "Searching…"
                : `${search.hits.length} result${search.hits.length === 1 ? "" : "s"}`}
              {search.truncated ? " (truncated)" : ""}
            </p>
          </div>
        )}

        {filesInView.size > 0 ? (
          <div className="flex shrink-0 items-center justify-between gap-2 px-3 pb-1">
            <button
              type="button"
              onClick={() => selection.setAll(filesInView, ftpSelecting, allVisibleSelected)}
              className="text-xs font-medium text-muted-foreground hover:text-foreground"
            >
              {allVisibleSelected ? "Deselect all" : "Select all"}
            </button>
            {selectedCount > 0 ? (
              <span className="font-mono text-xs tabular-nums text-muted-foreground">
                {selectedCount} selected
              </span>
            ) : null}
          </div>
        ) : null}

        {/* Whole list scrolls horizontally so long names stay readable; checkbox sticks left. */}
        <div className="min-h-0 flex-1 overflow-x-auto overflow-y-auto overscroll-contain px-0 pb-4 select-none">
          {renderList()}
        </div>

        {searching ? (
          <div className="shrink-0 border-t border-border px-3 py-2">
            <Button type="button" variant="secondary" className="w-full" onClick={toggleSearchMode}>
              {searchMode === "ftp" ? "Local search" : "FTP search"}
            </Button>
          </div>
        ) : null}

        {selectedCount > 0 ? (
          <SelectionBar count={selectedCount} queueLabel={queueOrNextLabel} onAdd={addSelected} />
        ) : null}
      </div>

      {watchingOpen ? (
        <AddFromWatchingDialog
          anilistUsername={anilistUsername}
          onAdd={onAdd}
          onClose={() => setWatchingOpen(false)}
          onAdded={close}
        />
      ) : null}
    </>
  );
}
