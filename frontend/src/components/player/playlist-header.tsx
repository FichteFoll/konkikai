import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ArrowDown,
  ArrowUp,
  CircleHelp,
  Group,
  ListPlus,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { MarkerDialog } from "@/components/player/marker-dialog";
import { PlaylistHelpSheet } from "@/components/player/playlist/playlist-help-sheet";
import { useCurrentRowDirection } from "@/components/player/playlist/use-current-row-direction";
import { centerCurrentRow } from "@/components/player/playlist/use-follow-current-row";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { playlistFilterCounts } from "@/lib/player/playlist-filter";
import { isQueueAction } from "@/lib/player/playlist-markers";
import { usePlayerStore } from "@/lib/player/store";

/**
 * Sticky playlist title with the filter toggle and the Add button, or the
 * actions for the selected rows while multi-selecting, and the filter input
 * below them while it is open.
 */
export function PlaylistHeader({
  selecting,
  selectedIds,
  onAdd,
  onDeleteSelection,
  onClearSelection,
}: {
  selecting: boolean;
  selectedIds: string[];
  onAdd: () => void;
  onDeleteSelection: () => void;
  onClearSelection: () => void;
}) {
  const playlist = usePlayerStore((s) => s.playlist);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const playNextMany = usePlayerStore((s) => s.playNextMany);
  const insertSection = usePlayerStore((s) => s.insertSection);
  const playlistFilter = usePlayerStore((s) => s.playlistFilter);
  const playlistFilterOpen = usePlayerStore((s) => s.playlistFilterOpen);
  const playlistFilterFocusEpoch = usePlayerStore((s) => s.playlistFilterFocusEpoch);
  const openPlaylistFilter = usePlayerStore((s) => s.openPlaylistFilter);
  const setPlaylistFilter = usePlayerStore((s) => s.setPlaylistFilter);
  const closePlaylistFilter = usePlayerStore((s) => s.closePlaylistFilter);
  const openPlaylistHelp = usePlayerStore((s) => s.openPlaylistHelp);
  const [groupOpen, setGroupOpen] = useState(false);
  const filterInputRef = useRef<HTMLInputElement>(null);
  const stickyRef = useRef<HTMLDivElement>(null);
  const currentRowDirection = useCurrentRowDirection(stickyRef);

  // Runs after the commit that renders the input, so opening focuses it at once.
  useEffect(() => {
    filterInputRef.current?.focus();
    filterInputRef.current?.select();
  }, [playlistFilterFocusEpoch]);

  const filterCounts = useMemo(
    () => playlistFilterCounts(playlist, playlistFilter),
    [playlist, playlistFilter],
  );
  const filtering = playlistFilter.trim() !== "";

  const count = selectedIds.length;
  const queue = isQueueAction(
    selectedIds.map((id) => playlist.findIndex((it) => it.id === id)).filter((i) => i >= 0),
    playlist.map((it) => it.source),
    currentIndex,
  );

  const playSelectionNext = () => {
    playNextMany(selectedIds);
    toast(
      count === 1
        ? queue
          ? "Queued"
          : "Play next"
        : queue
          ? `Queued ${count}`
          : `${count} play next`,
    );
    onClearSelection();
  };

  const jumpToCurrentRow = () => {
    const root = stickyRef.current?.closest<HTMLElement>("[data-playlist-root]");
    if (root) centerCurrentRow(root, "smooth");
  };

  return (
    <>
      {/*
        Top padding lives ON the sticky header (not the scroll section).
        Section pt-* left a gap above sticky top-0 so rows scrolled through
        and stayed visible above the title/Add chrome.
      */}
      <div
        ref={stickyRef}
        data-playlist-sticky
        className="sticky top-0 z-20 -mx-4 mb-3 flex flex-col gap-2 border-b border-border/40 bg-background px-4 pt-4 pb-2.5 md:-mx-6 md:px-6 md:pt-4"
      >
        <div className="flex items-end justify-between gap-2">
          {selecting ? (
            <div className="flex min-w-0 flex-1 items-center gap-1.5">
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="shrink-0"
                onClick={onClearSelection}
                aria-label="Clear selection"
                title="Clear selection"
              >
                <X className="size-4" />
              </Button>
              <h2 className="truncate text-base font-medium tracking-tight text-muted-foreground">
                <span className="font-mono tabular-nums">{count}</span> selected
              </h2>
            </div>
          ) : (
            <div className="min-w-0 flex-1">
              <h2 className="truncate text-base font-medium tracking-tight text-muted-foreground">
                Syncplay Playlist
                <span className="ml-2 font-mono text-sm font-normal tabular-nums opacity-80">
                  {filtering
                    ? `${filterCounts.matches} / ${filterCounts.total}`
                    : filterCounts.total}
                </span>
              </h2>
            </div>
          )}
          {!selecting && currentRowDirection ? (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              className="shrink-0"
              onClick={jumpToCurrentRow}
              aria-label="Jump to the current item"
              title="Jump to the current item"
            >
              {currentRowDirection === "up" ? (
                <ArrowUp className="size-4" />
              ) : (
                <ArrowDown className="size-4" />
              )}
            </Button>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="shrink-0"
            onClick={openPlaylistFilter}
            aria-label="Filter playlist"
            title="Filter playlist"
          >
            <Search className="size-4" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            className="shrink-0"
            onClick={openPlaylistHelp}
            aria-label="Playlist help"
            title="Playlist help (?)"
          >
            <CircleHelp className="size-4" />
          </Button>
          {selecting ? (
            <div
              className="flex shrink-0 items-center justify-end gap-1.5"
              data-playlist-selection-actions
            >
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={count === 0}
                onClick={playSelectionNext}
                aria-label={queue ? "Queue" : "Play next"}
                title={queue ? "Queue" : "Play next"}
              >
                <ListPlus className="size-4" />
                <ActionLabel>{queue ? "Queue" : "Next"}</ActionLabel>
                {count > 0 ? (
                  <span className="font-mono text-xs tabular-nums opacity-70">{count}</span>
                ) : null}
              </Button>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={count === 0}
                onClick={() => setGroupOpen(true)}
                aria-label="Group"
                title="Group"
              >
                <Group className="size-4" />
                <ActionLabel>Group</ActionLabel>
              </Button>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                className="text-destructive hover:text-destructive"
                disabled={count === 0}
                onClick={onDeleteSelection}
                aria-label="Delete"
                title="Delete selected (Del)"
              >
                <Trash2 className="size-4" />
                <ActionLabel>Delete</ActionLabel>
              </Button>
            </div>
          ) : (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              className="shrink-0"
              onClick={onAdd}
            >
              <Plus className="size-4" />
              Add
            </Button>
          )}
        </div>
        {playlistFilterOpen ? (
          <div className="flex items-center gap-1.5">
            <Input
              ref={filterInputRef}
              type="search"
              data-playlist-filter
              placeholder="Filter playlist"
              aria-label="Filter playlist"
              value={playlistFilter}
              onChange={(e) => setPlaylistFilter(e.target.value)}
              onKeyDown={(e) => {
                if (e.key !== "Escape") return;
                // Keeps the global Escape layers (dialogs, sheets) from reacting too
                e.preventDefault();
                closePlaylistFilter();
              }}
              // The X button below clears and closes; the native cancel icon would only clear
              className="h-9 [&::-webkit-search-cancel-button]:appearance-none"
            />
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              className="shrink-0"
              onClick={closePlaylistFilter}
              aria-label="Clear filter"
              title="Clear filter"
            >
              <X className="size-4" />
            </Button>
          </div>
        ) : null}
      </div>
      {groupOpen ? (
        <MarkerDialog
          title="Group selection"
          description="Moves the selected rows together into a new section with this name."
          allowSeparator={false}
          onClose={() => setGroupOpen(false)}
          onSave={(name) => {
            if (!insertSection(name, selectedIds)) {
              toast.error("Only separators and markers are selected");
              return;
            }
            onClearSelection();
          }}
        />
      ) : null}
      <PlaylistHelpSheet />
    </>
  );
}

/** Selection action label, hidden on phone widths where the icon alone has to do. */
function ActionLabel({ children }: { children: ReactNode }) {
  return <span className="hidden sm:inline">{children}</span>;
}
