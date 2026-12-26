import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  CircleHelp,
  FolderInput,
  Group,
  ListEnd,
  ListPlus,
  ListX,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { MarkerDialog } from "@/components/player/marker-dialog";
import {
  MenuGroup,
  PointMenuTrigger,
  SendToMenuItems,
  type MenuAnchor,
} from "@/components/player/menu-parts";
import { NewSubplaylistButton, PlaylistTabs } from "@/components/player/playlist-tabs";
import { PlaylistHelpSheet } from "@/components/player/playlist/playlist-help-sheet";
import { useCurrentRowDirection } from "@/components/player/playlist/use-current-row-direction";
import { centerCurrentRow } from "@/components/player/playlist/use-follow-current-row";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import type { ListEditor } from "@/lib/player/list-editor";
import { playlistFilterCounts, type PlaylistTitleNames } from "@/lib/player/playlist-filter";
import { isQueueAction, isQueueActionForAppended } from "@/lib/player/playlist-markers";
import { usePlayerStore } from "@/lib/player/store";
import type { MediaItem } from "@/lib/player/types";
import { cn } from "@/lib/utils";

/**
 * Sticky playlist title with the filter toggle and the Add button, or the
 * actions for the selected rows while multi-selecting, and the filter input
 * below them while it is open. The sub-playlist tabs sit above the title.
 */
export function PlaylistHeader({
  selecting,
  selectedIds,
  onAdd,
  onDeleteSelection,
  onClearSelection,
  onCollapse,
  active = true,
  titleNames,
  items,
  sub = false,
  editor,
  onPlaySelectionNext,
  moveTargets = [],
  onSendSelection,
  onRemoveSelectionEverywhere,
  selectionMenuAnchor,
  onSelectionMenuClose,
}: {
  selecting: boolean;
  selectedIds: string[];
  onAdd: () => void;
  onDeleteSelection: () => void;
  onClearSelection: () => void;
  /** Closes the playlist sheet; shows its drag handle and collapse button when given. */
  onCollapse?: () => void;
  /** Whether the playlist is visible; the filter input is only focused while it is. */
  active?: boolean;
  /** AniList names of the matched rows, which the filter also searches. */
  titleNames?: PlaylistTitleNames;
  /** Rows of the shown list. */
  items: MediaItem[];
  /** The shown list is a sub-playlist: nothing in it plays next. */
  sub?: boolean;
  /** Editor of the shown list, for grouping the selection. */
  editor: ListEditor;
  /** Sub-playlist: copies the selection into the room's playlist instead of the main play-next. */
  onPlaySelectionNext?: () => void;
  /** Sub-playlists "Move to ..." and "Copy to ..." offer; without any the buttons are left out. */
  moveTargets?: readonly { id: string; name: string }[];
  onSendSelection?: (to: string, copy: boolean) => void;
  /** "Remove, including sub-playlists" of the selection; left out when not given. */
  onRemoveSelectionEverywhere?: () => void;
  /** Where a selected row was right-clicked: opens the selection's actions as a menu there. */
  selectionMenuAnchor?: MenuAnchor | null;
  onSelectionMenuClose?: () => void;
}) {
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  // A sub-playlist's rows go into the room's playlist like rows appended from the add sheet.
  const subQueue = usePlayerStore(
    (s) => sub && isQueueActionForAppended(s.playlistPaths, s.currentIndex),
  );
  const playNextMany = usePlayerStore((s) => s.playNextMany);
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
  // Mounted inactive (the closed sheet), the current epoch counts as handled, so that
  // opening the sheet later does not focus an already open filter and pop up the keyboard.
  const focusedEpoch = useRef<number | undefined>(active ? undefined : playlistFilterFocusEpoch);

  // Runs after the commit that renders the input, so opening focuses it at once.
  // Focusing inside the inert, hidden sheet would be ignored, hence the wait for `active`.
  useEffect(() => {
    if (!active || focusedEpoch.current === playlistFilterFocusEpoch) return;
    focusedEpoch.current = playlistFilterFocusEpoch;
    // Without scrolling, which would undo the sheet's centering on the current row.
    filterInputRef.current?.focus({ preventScroll: true });
    filterInputRef.current?.select();
  }, [playlistFilterFocusEpoch, active]);

  const filterCounts = useMemo(
    () => playlistFilterCounts(items, playlistFilter, titleNames),
    [items, playlistFilter, titleNames],
  );
  const filtering = playlistFilter.trim() !== "";

  const count = selectedIds.length;
  const queue = sub
    ? subQueue
    : isQueueAction(
        selectedIds.map((id) => items.findIndex((it) => it.id === id)).filter((i) => i >= 0),
        items.map((it) => it.source),
        currentIndex,
      );

  const playSelectionNext = () => {
    if (onPlaySelectionNext) {
      onPlaySelectionNext();
      return;
    }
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

  const PlayNextIcon = queue ? ListEnd : ListPlus;
  const canPlayNext = !sub || onPlaySelectionNext != null;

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
        className={cn(
          "sticky top-0 z-20 flex flex-col gap-2 border-b border-border bg-background px-4 pb-2.5 md:px-6 md:pt-4",
          // The sheet covers the notch area (viewport-fit=cover) and drags by this header.
          onCollapse ? "touch-none pt-safe" : "pt-4",
        )}
      >
        {onCollapse ? (
          <span
            aria-hidden="true"
            className="absolute top-1.5 left-1/2 h-1 w-10 -translate-x-1/2 rounded-full bg-muted-foreground/30"
          />
        ) : null}
        <PlaylistTabs />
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
            <div
              className={onCollapse ? "flex min-w-0 flex-1 items-center gap-1.5" : "min-w-0 flex-1"}
            >
              {onCollapse ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  className="shrink-0"
                  onClick={onCollapse}
                  aria-label="Close playlist"
                  title="Close playlist"
                >
                  <ChevronDown className="size-4" />
                </Button>
              ) : null}
              <h2 className="truncate text-xl font-black text-foreground">
                Playlist
                <span className="ml-2 font-mono text-sm font-normal text-muted-foreground tabular-nums">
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
          {!selecting ? <NewSubplaylistButton /> : null}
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
              {canPlayNext ? (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={count === 0}
                  onClick={playSelectionNext}
                  aria-label={queue ? "Queue" : "Play next"}
                  title={queue ? "Queue" : "Play next"}
                >
                  <PlayNextIcon className="size-4" />
                  <ActionLabel>{queue ? "Queue" : "Next"}</ActionLabel>
                  {count > 0 ? (
                    <span className="font-mono text-xs tabular-nums opacity-70">{count}</span>
                  ) : null}
                </Button>
              ) : null}
              {moveTargets.length > 0 && onSendSelection ? (
                // One button for both, so that the phone's header keeps its width.
                <DropdownMenu modal={false}>
                  <DropdownMenuTrigger asChild>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      disabled={count === 0}
                      aria-label="Move or copy to ..."
                      title="Move or copy to ..."
                    >
                      <FolderInput className="size-4" />
                      <ActionLabel>Move or copy</ActionLabel>
                    </Button>
                  </DropdownMenuTrigger>
                  {/* An overlay of the selection, so that picking a list does not clear it first. */}
                  <DropdownMenuContent data-overlay align="end" className="w-44">
                    <SendToMenuItems targets={moveTargets} onSend={onSendSelection} />
                  </DropdownMenuContent>
                </DropdownMenu>
              ) : null}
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
              {onRemoveSelectionEverywhere ? (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  className="text-destructive hover:text-destructive"
                  disabled={count === 0}
                  onClick={onRemoveSelectionEverywhere}
                  aria-label="Remove, including sub-playlists"
                  title="Remove, including sub-playlists"
                >
                  <ListX className="size-4" />
                </Button>
              ) : null}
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
      {selecting && selectionMenuAnchor?.row.isConnected ? (
        <DropdownMenu
          open
          onOpenChange={(open) => {
            if (!open) onSelectionMenuClose?.();
          }}
          modal={false}
        >
          <PointMenuTrigger {...selectionMenuAnchor} />
          {/* An overlay of the selection, so that choosing an action does not clear it first. */}
          <DropdownMenuContent
            data-overlay
            align="start"
            sideOffset={4}
            className="max-h-(--radix-dropdown-menu-content-available-height) w-52 overflow-y-auto"
          >
            <DropdownMenuLabel>{count} selected</DropdownMenuLabel>
            <MenuGroup>
              {canPlayNext ? (
                <DropdownMenuItem onSelect={playSelectionNext}>
                  <PlayNextIcon className="size-3.5 shrink-0" />
                  {queue ? "Queue" : "Play next"}
                </DropdownMenuItem>
              ) : null}
            </MenuGroup>
            <MenuGroup>
              {moveTargets.length > 0 && onSendSelection ? (
                <SendToMenuItems targets={moveTargets} onSend={onSendSelection} />
              ) : null}
              <DropdownMenuItem onSelect={() => setGroupOpen(true)}>
                <Group className="size-3.5 shrink-0" />
                Group
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={onClearSelection}>
                <X className="size-3.5 shrink-0" />
                Clear selection
              </DropdownMenuItem>
            </MenuGroup>
            <MenuGroup>
              <DropdownMenuItem
                onSelect={onDeleteSelection}
                className="text-destructive focus:text-destructive"
              >
                <Trash2 className="size-3.5 shrink-0" />
                Delete
              </DropdownMenuItem>
              {onRemoveSelectionEverywhere ? (
                <DropdownMenuItem
                  onSelect={onRemoveSelectionEverywhere}
                  className="text-destructive focus:text-destructive"
                >
                  <ListX className="size-3.5 shrink-0" />
                  Remove, including sub-playlists
                </DropdownMenuItem>
              ) : null}
            </MenuGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : null}
      {groupOpen ? (
        <MarkerDialog
          title="Group selection"
          description="Moves the selected rows together into a new section with this name."
          allowSeparator={false}
          onClose={() => setGroupOpen(false)}
          onSave={(name) => {
            if (!editor.insertSection(name, selectedIds)) {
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
