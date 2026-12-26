import { useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Search, X } from "lucide-react";
import { toast } from "sonner";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { BrowseBar } from "@/components/player/add-sheet/browse-bar";
import { MediaDirRow, MediaFileRow, MediaList } from "@/components/player/add-sheet/media-list";
import { PathTab } from "@/components/player/add-sheet/path-tab";
import { SelectionBar } from "@/components/player/add-sheet/selection-bar";
import { joinFtpPath, useFtpBrowser } from "@/components/player/add-sheet/use-ftp-browser";
import { rootLabel, useMediaBrowser } from "@/components/player/add-sheet/use-media-browser";
import { useMediaSearch, type SearchMode } from "@/components/player/add-sheet/use-media-search";
import { useFileSelection } from "@/components/player/add-sheet/use-file-selection";
import { SearchTab } from "@/components/player/add-sheet/search-tab";
import { useFtpConfigured } from "@/lib/player/use-ftp-configured";
import { WatchingTab } from "@/components/player/add-sheet/watching-tab";
import { AnilistIcon } from "@/components/player/anilist-icon";
import { addSheetTabs, initialAddSheetTab, type AddSheetTabId } from "@/lib/player/add-sheet-tabs";
import { konkikaiApi } from "@/lib/player/api";
import { vibrate } from "@/lib/player/feedback";
import { loadPersistedSettings, persistSettings } from "@/lib/player/persisted-settings";
import { isQueueActionForAppended } from "@/lib/player/playlist-markers";
import { usePlayerStore } from "@/lib/player/store";
import type { MediaItem } from "@/lib/player/types";
import type { AnilistAccountStatus } from "@/lib/player/use-anilist-account";
import type { PathAdd } from "@/lib/player/playlist-edits";
import { cn } from "@/lib/utils";

type AddSheetProps = {
  onOpenChange: (open: boolean) => void;
  /** Adds an entry to the selected tab's list. */
  onAdd: (value: string) => MediaItem | null;
  /** Name of the selected sub-playlist the entries go to; null for the room's playlist. */
  targetName?: string | null;
  /**
   * Sub-playlist target: copies added entries into the room's playlist for "Add & Next/Queue".
   * Without it that action is left out for a sub-playlist.
   */
  onPullIntoRoom?: (paths: string[]) => void;
  anilistUsername?: string;
  anilistLoggedIn?: boolean;
  /** The logged-in AniList account, used by the AniList tabs. */
  anilistAccountName?: string;
  anilistAccountStatus?: AnilistAccountStatus;
  /** Loads the AniList status again, offered when it failed. */
  onAnilistRetry?: () => void;
};

const ARROW_STEPS: Record<string, number> = {
  ArrowRight: 1,
  ArrowDown: 1,
  ArrowLeft: -1,
  ArrowUp: -1,
};

export function AddSheet({ open, ...props }: AddSheetProps & { open: boolean }) {
  return (
    <Sheet open={open} onOpenChange={props.onOpenChange}>
      <SheetContent
        side="bottom"
        className="flex h-[85dvh] flex-col overflow-hidden p-0 pb-safe md:h-[75dvh]"
      >
        {/* Mounted only while open, so every open starts from a clean state. */}
        <AddSheetBody {...props} />
      </SheetContent>
    </Sheet>
  );
}

function queueFtpDownload(path: string, name: string) {
  void konkikaiApi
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
  targetName = null,
  onPullIntoRoom,
  anilistUsername = "",
  anilistLoggedIn = false,
  anilistAccountName = "",
  anilistAccountStatus = "loading",
  onAnilistRetry = () => {},
}: AddSheetProps) {
  const { configured: sftpConfigured } = useFtpConfigured();
  const playNextMany = usePlayerStore((s) => s.playNextMany);
  const playlistPaths = usePlayerStore((s) => s.playlistPaths);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const queueOrNextLabel = isQueueActionForAppended(playlistPaths, currentIndex) ? "Queue" : "Next";

  const tabs = addSheetTabs(anilistLoggedIn);
  const [requestedTab, setRequestedTab] = useState(() =>
    initialAddSheetTab(tabs, loadPersistedSettings().addSheetTab),
  );
  // Re-checked on every render, so that a logout while open falls back to Browse.
  const tab = initialAddSheetTab(tabs, requestedTab);
  // Listing starts on the first visit to Browse and stays on, since both browsers re-list
  // whenever they turn active and FTP listing is slow.
  const [browseShown, setBrowseShown] = useState(tab === "browse");
  // Also covers the fallback to Browse after a logout while the AniList tab was open.
  if (tab === "browse" && !browseShown) setBrowseShown(true);
  const [watchingBusy, setWatchingBusy] = useState(false);
  const tabRefs = useRef(new Map<AddSheetTabId, HTMLButtonElement>());
  const baseId = useId();
  const tabId = (id: AddSheetTabId) => `${baseId}-tab-${id}`;
  const panelId = `${baseId}-panel`;

  const [searchMode, setSearchMode] = useState<SearchMode>("local");
  /** Pseudo-root tab for FTP browsing. */
  const [ftpTab, setFtpTab] = useState(false);
  const selection = useFileSelection();

  const browser = useMediaBrowser(browseShown && !ftpTab);
  const effectiveSearchMode = sftpConfigured ? searchMode : "local";
  const search = useMediaSearch(effectiveSearchMode, browser.available);
  const ftp = useFtpBrowser(browseShown && sftpConfigured && ftpTab && !search.searching);
  const { searching } = search;

  const close = () => onOpenChange(false);
  const addPath = (path: string): PathAdd => (onAdd(path) ? "added" : null);

  const selectTab = (id: AddSheetTabId) => {
    if (id === tab) return;
    setRequestedTab(id);
    persistSettings({ addSheetTab: id });
  };

  const onTabKeyDown = (event: KeyboardEvent) => {
    const step = ARROW_STEPS[event.key];
    if (!step || watchingBusy) return;
    event.preventDefault();
    const index = tabs.findIndex((t) => t.id === tab);
    const next = tabs[(index + step + tabs.length) % tabs.length];
    selectTab(next.id);
    tabRefs.current.get(next.id)?.focus();
  };

  /** The list the entries go to, as toasts name it. */
  const listName = targetName ?? "playlist";

  const finishAdd = (added: MediaItem[], skipped: number, queue: boolean) => {
    if (added.length > 0) {
      const extra = skipped > 0 ? ` (${skipped} already in ${listName})` : "";
      if (queue && targetName != null) {
        // Added to the sub-playlist, and copied from there into the room's playlist.
        onPullIntoRoom?.(added.map((i) => i.source));
        const where = queueOrNextLabel === "Queue" ? "queued" : "playing next";
        const what = added.length === 1 ? "" : ` ${added.length} items`;
        toast(`Added${what} to ${targetName}, ${where}${extra}`);
        vibrate(10);
        close();
        return;
      }
      if (queue) playNextMany(added.map((i) => i.id));
      const verb = queue ? (queueOrNextLabel === "Queue" ? "Queued" : "Added next") : "Added";
      const single = targetName == null ? `${verb} in Syncplay playlist` : `Added to ${targetName}`;
      toast((added.length === 1 ? single : `${verb} ${added.length} items`) + extra);
      vibrate(10);
      close();
    } else if (skipped > 0) {
      toast.error(
        skipped === 1
          ? `Already in ${listName}`
          : `All ${skipped} selected items are already in the ${listName}`,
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
      toast(targetName == null ? "Added to Syncplay playlist" : `Added to ${targetName}`);
      vibrate(10);
      close();
    } else {
      toast.error(`Already in ${listName}`);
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
  const ftpSelecting = searching ? effectiveSearchMode === "ftp" : Boolean(sftpConfigured && ftpTab);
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
          Media browser unavailable - use the Path / URL tab.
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
          notes={search.warnings}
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

  const renderBrowse = () => (
    <>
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
          showFtp={sftpConfigured}
          roots={browser.roots}
          rootIndex={browser.rootIndex}
          ftpTab={ftpTab}
          segments={ftpTab ? ftp.segments : browser.segments}
          onSelectRoot={selectRoot}
          onSelectFtp={selectFtp}
          onHome={ftpTab ? ftp.goRoot : browser.goRoot}
          onCrumb={ftpTab ? ftp.goCrumb : browser.goCrumb}
          onRefresh={ftpTab ? ftp.refresh : undefined}
          refreshing={ftpTab && ftp.loading}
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

      {searching && sftpConfigured ? (
        <div className="shrink-0 border-t border-border px-3 py-2">
          <Button type="button" variant="secondary" className="w-full" onClick={toggleSearchMode}>
            {searchMode === "ftp" ? "Local search" : "SFTP search"}
          </Button>
        </div>
      ) : null}

      {selectedCount > 0 ? (
        <SelectionBar
          count={selectedCount}
          queueLabel={queueOrNextLabel}
          target={targetName}
          canQueue={targetName == null || onPullIntoRoom != null}
          onAdd={addSelected}
        />
      ) : null}
    </>
  );

  const renderPanel = () => {
    if (tab === "path") return <PathTab onSubmit={submit} />;
    if (tab === "anilist-progress") {
      return (
        <WatchingTab
          accountName={anilistAccountName}
          accountStatus={anilistAccountStatus}
          onRetry={onAnilistRetry}
          onAdd={onAdd}
          onAdded={close}
          onBusyChange={setWatchingBusy}
        />
      );
    }
    if (tab === "anilist-search") {
      return (
        <SearchTab
          accountName={anilistAccountName}
          onAdd={onAdd}
          onAdded={close}
          onBusyChange={setWatchingBusy}
        />
      );
    }
    return renderBrowse();
  };

  return (
    <>
      <SheetHeader>
        {targetName == null ? (
          <SheetTitle className="sr-only">Add files</SheetTitle>
        ) : (
          <SheetTitle className="truncate px-4 pt-3 text-base">{`Add to ${targetName}`}</SheetTitle>
        )}
      </SheetHeader>

      <div
        role="tablist"
        aria-label="Add from"
        className="flex shrink-0 gap-2 overflow-x-auto border-b border-border px-4 pt-2 pb-3"
        onKeyDown={onTabKeyDown}
      >
        {tabs.map(({ id, label }) => {
          const selected = id === tab;
          return (
            <button
              key={id}
              ref={(el) => {
                if (el) tabRefs.current.set(id, el);
                else tabRefs.current.delete(id);
              }}
              id={tabId(id)}
              type="button"
              role="tab"
              aria-selected={selected}
              aria-controls={panelId}
              tabIndex={selected ? 0 : -1}
              disabled={watchingBusy}
              className={cn(
                "inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full px-4 text-sm font-medium whitespace-nowrap transition-colors focus-visible:ring-2 focus-visible:ring-ring/70 focus-visible:outline-none disabled:opacity-50",
                selected
                  ? "bg-primary text-primary-foreground"
                  : "bg-secondary text-muted-foreground hover:text-foreground",
              )}
              onClick={() => selectTab(id)}
            >
              {id === "anilist-progress" || id === "anilist-search" ? <AnilistIcon /> : null}
              {label}
            </button>
          );
        })}
      </div>

      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={tabId(tab)}
        className="flex min-h-0 flex-1 flex-col"
      >
        {renderPanel()}
      </div>
    </>
  );
}
