import { memo, useCallback, useMemo, useRef, useState, type ComponentType } from "react";
import { createPortal } from "react-dom";
import { ListEnd, ListStart, Play } from "lucide-react";
import { useFtpConfigured } from "@/lib/player/use-ftp-configured";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/player/confirm-dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
} from "@/components/ui/dropdown-menu";
import { MarkerDialog } from "@/components/player/marker-dialog";
import { MediaLinksMenu } from "@/components/player/media-links-menu";
import {
  PointMenuTrigger,
  type ClientPoint,
  type MenuAnchor,
} from "@/components/player/menu-parts";
import { AnilistMappingDialog } from "@/components/player/playlist/anilist-mapping-dialog";
import { DragCancelZone } from "@/components/player/playlist/drag-cancel-zone";
import { DragGhost } from "@/components/player/playlist/drag-ghost";
import { EditPathDialog } from "@/components/player/playlist/edit-path-dialog";
import { EpisodeDownloadDialog } from "@/components/player/playlist/episode-download-dialog";
import { FileDropZone } from "@/components/player/playlist/file-drop-zone";
import { MarkWatchedDialog } from "@/components/player/playlist/mark-watched-dialog";
import { SectionEndRow } from "@/components/player/playlist/marker-rows";
import { PlaylistRow } from "@/components/player/playlist/playlist-row";
import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import { useCollapsedSections } from "@/components/player/playlist/use-collapsed-sections";
import { useDownloadPrompt } from "@/components/player/playlist/use-download-prompt";
import { useFollowCurrentRow } from "@/components/player/playlist/use-follow-current-row";
import { useMissingLocalSources } from "@/components/player/playlist/use-missing-local-sources";
import { useUntrustedSources } from "@/components/player/playlist/use-untrusted-sources";
import { usePlaylistDrag } from "@/components/player/playlist/use-playlist-drag";
import { usePlaylistFileDrop } from "@/components/player/playlist/use-playlist-file-drop";
import {
  usePlaylistSelection,
  type PlaylistSelectionChange,
} from "@/components/player/playlist/use-playlist-selection";
import {
  markWatchedErrorMessage,
  anilistNextEpisode,
  anilistNextRedundant,
  markWatchedTarget,
  scoreTarget,
  type MarkWatchedChoice,
} from "@/lib/player/anilist-mark";
import {
  anilistEpisodeTooltip,
  anilistTitleTone,
  anilistTitleTooltip,
  episodeNumberFromLabel,
  episodeOrderWarningIds,
  episodePositionsByMedia,
  rowEpisodeTone,
  type EpisodePosition,
  type SubplaylistSequence,
} from "@/lib/player/anilist-tones";
import { displayTitle } from "@/lib/player/anilist-title-language";
import { konkikaiApi, type AnilistMarkWatchedResult } from "@/lib/player/api";
import { canMatch } from "@/lib/player/link-match";
import { playlistView } from "@/lib/player/playlist-filter";
import {
  formatPlaylistMarker,
  isQueueAction,
  markerInsertIndex,
  parsePlaylistMarker,
  playlistSections,
  queueActionsByRow,
  sectionEnds as findSectionEnds,
} from "@/lib/player/playlist-markers";
import { anilistMediaUrl } from "@/lib/player/external-links";
import { openExternalSync } from "@/lib/player/open-external";
import { addEpisodeAfter } from "@/lib/player/row-lookups";
import type { ListEditor } from "@/lib/player/list-editor";
import { nextEpisodeGoesToEnd, type PathAdd } from "@/lib/player/playlist-edits";
import { openScoreDialog } from "@/lib/player/score-dialog-request";
import { usePlayerStore } from "@/lib/player/store";
import {
  PLAYED_SECTION,
  type PullAction,
  type SubplaylistMembership,
} from "@/lib/player/subplaylists";
import { domainOf, trustDomain } from "@/lib/player/trusted-domains";
import type { SwipeActionId } from "@/lib/player/swipe-actions";
import type { MediaItem } from "@/lib/player/types";
import { seriesTitleForAnilist, showAnilistToast } from "@/lib/player/use-anilist-sync";

/**
 * The Syncplay playlist with sections, multi-select, configurable swipe actions,
 * pointer reordering and AniList color hints.
 */
export const Playlist = memo(function Playlist({
  items,
  currentId,
  playing,
  onPlay,
  onPlayNext,
  onPlayNextMany,
  onRemoveMany,
  onReorderMany,
  onUpdateItem,
  onSelectionChange,
  onSelectionMenu,
  selectionClearEpoch = 0,
  anilistUsername = "",
  anilistLoggedIn = false,
  anilistInfo,
  onAddAfterRow,
  currentItemMenuTarget,
  editor,
  variant = "main",
  queuedIds = NO_IDS,
  playedIds = NO_IDS,
  toneSequence,
  onPull,
  moveTargets = NO_TARGETS,
  onSendTo,
  onRemoveEverywhere,
  onDropOnList,
  subplaylistMemberships = NO_MEMBERSHIPS,
}: {
  items: MediaItem[];
  currentId: string | null;
  playing: boolean;
  onPlay: (index: number) => void;
  onPlayNext: (id: string) => void;
  onPlayNextMany: (ids: string[]) => void;
  onRemoveMany: (ids: string[], message?: string) => void;
  onReorderMany: (ids: string[], to: number) => void;
  onUpdateItem: (id: string, nextRaw: string) => void;
  onSelectionChange?: (state: PlaylistSelectionChange) => void;
  /** A selected row was right-clicked: show the actions of the selection there. */
  onSelectionMenu?: (anchor: MenuAnchor) => void;
  /** Increment to force-exit multi-select (e.g. after header Next/Delete). */
  selectionClearEpoch?: number;
  anilistUsername?: string;
  anilistLoggedIn?: boolean;
  /** AniList match and list info by source, looked up by the caller. */
  anilistInfo: Record<string, AnilistRowInfo>;
  onAddAfterRow?: (id: string, path: string) => PathAdd;
  /** Element that receives the current item's menu through a portal, if any. */
  currentItemMenuTarget?: HTMLElement | null;
  /** Editor of the shown list, for file drops, markers, sections, drags and downloads. */
  editor: ListEditor;
  /**
   * `"sub"` shows a sub-playlist: nothing plays in it, its played section starts collapsed,
   * and the play swipes are left out.
   */
  variant?: "main" | "sub";
  /** Sub variant: rows whose entry waits in the room's playlist. */
  queuedIds?: ReadonlySet<string>;
  /** Sub variant: rows of the played section, dimmed like the rows above the main playlist's current one. */
  playedIds?: ReadonlySet<string>;
  /** Sub variant: the combined sequence that rates the AniList colours and order warnings. */
  toneSequence?: SubplaylistSequence;
  /**
   * Sub variant: copies rows into the room's playlist ("Queue", "Play next", "Play now"),
   * which takes the place of playing them.
   */
  onPull?: (ids: string[], action: PullAction) => void;
  /** Sub-playlists "Move to ..." and "Copy to ..." offer; none hides both. */
  moveTargets?: readonly MoveTarget[];
  /** Moves the rows `ids` to sub-playlist `to`, or copies them with `copy`. */
  onSendTo?: (ids: string[], to: string, copy: boolean) => void;
  /** Main variant while sub-playlists exist: "Remove, including sub-playlists". */
  onRemoveEverywhere?: (ids: string[]) => void;
  /** Rows dropped on a playlist tab, by the tab's list id. */
  onDropOnList?: (ids: string[], list: string) => void;
  /** Main variant: the sub-playlists that also hold each row's entry, by item id. */
  subplaylistMemberships?: ReadonlyMap<string, SubplaylistMembership[]>;
}) {
  const sub = variant === "sub";
  const { configured: sftpConfigured } = useFtpConfigured();

  const [editing, setEditing] = useState<MediaItem | null>(null);
  const [mappingItem, setMappingItem] = useState<MediaItem | null>(null);
  /** Row index the new marker goes below, while the add-marker dialog is open. */
  const [markerAfter, setMarkerAfter] = useState<number | null>(null);
  const { collapsedSections, toggleSection, renameCollapsedSection } = useCollapsedSections(
    items,
    { defaultCollapsed: sub ? isPlayedSectionStart : undefined },
  );
  const playlistFilter = usePlayerStore((s) => s.playlistFilter);
  const swipeLeft = usePlayerStore((s) => s.swipeLeft);
  const swipeRight = usePlayerStore((s) => s.swipeRight);
  const anilistTitleLanguage = usePlayerStore((s) => s.anilistTitleLanguage);
  const view = useMemo(
    () =>
      playlistView(items, {
        query: playlistFilter,
        collapsed: collapsedSections,
        currentId,
        titleNames: anilistInfo,
      }),
    [items, playlistFilter, collapsedSections, currentId, anilistInfo],
  );
  /**
   * Removal of non-empty sections that awaits a choice: with or without their rows.
   * `ids` are removed either way (the section markers, plus other selected rows),
   * `memberIds` only with "Remove all".
   */
  const [sectionRemoval, setSectionRemoval] = useState<{
    ids: string[];
    names: string[];
    memberIds: string[];
  } | null>(null);
  /** Latest info for the swipe handlers, which stay stable for the memoized rows. */
  const anilistInfoRef = useRef(anilistInfo);
  anilistInfoRef.current = anilistInfo;
  const { markRowWatched, markWatchedDialog } = useMarkWatched(anilistInfo);
  const selection = usePlaylistSelection(items, {
    onSelectionChange,
    selectionClearEpoch,
    hiddenBy: view.hiddenBy,
  });
  const {
    selecting,
    selectedIds,
    enterSelect,
    exitSelect,
    toggleSelect,
    shiftSelect,
    bulkSwipeOffset,
    bulkSwiping,
    onSharedSwipeOffset,
  } = selection;

  const listRef = useRef<HTMLUListElement>(null);
  useFollowCurrentRow(listRef, currentId);
  const {
    isMissing: isMissingLocal,
    isPartial: isPartialLocal,
    markPartial,
  } = useMissingLocalSources(items, currentId);
  /**
   * Latest props and state for the row callbacks, which read it when called,
   * so that they keep their identity and do not re-render every memoized row
   * when the list, the selection or the focused entry changes.
   */
  const latest = {
    items,
    currentId,
    selecting,
    selectedIds,
    isMissingLocal,
    isPartialLocal,
    onPlay,
    onPlayNext,
    onPlayNextMany,
    onRemoveMany,
    onAddAfterRow,
    onPull,
    onSendTo,
    onRemoveEverywhere,
  };
  const latestRef = useRef(latest);
  latestRef.current = latest;
  /** Remove `ids`, asking first when they include the start of a section with other rows. */
  const removeRows = useCallback((ids: string[]) => {
    const { items, onRemoveMany } = latestRef.current;
    const sections = playlistSections(items.map((it) => it.source));
    const removing = new Set(ids);
    const names: string[] = [];
    const memberIds: string[] = [];
    items.forEach((item, index) => {
      if (!removing.has(item.id)) return;
      const marker = parsePlaylistMarker(item.source);
      if (marker?.kind !== "section") return;
      const members = items.filter((it, i) => sections[i] === index && !removing.has(it.id));
      if (members.length === 0) return;
      names.push(marker.name);
      memberIds.push(...members.map((it) => it.id));
    });
    if (memberIds.length > 0) setSectionRemoval({ ids, names, memberIds });
    else onRemoveMany(ids);
  }, []);
  const removeRow = useCallback((id: string) => removeRows([id]), [removeRows]);
  const isUntrusted = useUntrustedSources(items);
  const isLocal = usePlayerStore((s) => s.isLocal);
  const downloadPrompt = useDownloadPrompt(
    items,
    currentId,
    isMissingLocal,
    isPartialLocal,
  );
  const { openForFocus: openDownloadForFocus } = downloadPrompt;
  /** Sub variant: the row whose double-click popup is open, and where it was clicked. */
  const [pullMenu, setPullMenu] = useState<{ id: string; point: ClientPoint } | null>(null);
  /**
   * Offer download only when the file is fully absent — not when a partial is already playing.
   * A sub-playlist row does not play itself: it asks how to get into the room's playlist instead.
   */
  const playRow = useCallback(
    (index: number, point?: ClientPoint) => {
      const { items, isMissingLocal, isPartialLocal, onPlay } = latestRef.current;
      const item = items[index];
      if (sub) {
        if (item && point) setPullMenu({ id: item.id, point });
        return;
      }
      if (item && isMissingLocal(item.source) && !isPartialLocal(item.source)) {
        openDownloadForFocus(item);
      }
      onPlay(index);
    },
    [sub, openDownloadForFocus],
  );
  const pullRow = useCallback(
    (id: string, action: PullAction) => latestRef.current.onPull?.([id], action),
    [],
  );
  const pullRowNext = useCallback((id: string) => pullRow(id, "next"), [pullRow]);
  const sendRowTo = useCallback(
    (id: string, to: string, copy: boolean) => latestRef.current.onSendTo?.([id], to, copy),
    [],
  );
  const removeRowEverywhere = useCallback(
    (id: string) => latestRef.current.onRemoveEverywhere?.([id]),
    [],
  );
  const insertFiles = useCallback(
    (files: File[], insertAt: number) => {
      let at = insertAt;
      for (const f of files) {
        if (f.name && editor.insertAt(at, f.name)) at += 1;
      }
      if (at === insertAt) return;
      toast.success(
        at - insertAt === 1 ? `Added ${files[0]?.name}` : `Added ${at - insertAt} files`,
      );
    },
    [editor],
  );

  /** Keep playlist scroll position stable across reorder / selection chrome changes. */
  const preserveScroll = useCallback((fn: () => void) => {
    const root =
      (listRef.current?.closest("[data-playlist-root]") as HTMLElement | null) ??
      (listRef.current?.closest(".overflow-y-auto") as HTMLElement | null);
    const top = root?.scrollTop ?? 0;
    fn();
    const restore = () => {
      if (root) root.scrollTop = top;
    };
    restore();
    requestAnimationFrame(() => {
      restore();
      requestAnimationFrame(restore);
    });
  }, []);

  /** Plays a row next or queues it; a sub-playlist row is always queued, as a copy in the room's playlist. */
  const playRowNext = useCallback(
    (id: string) => {
      // play-next reorders rows; without this the scrollport jumps under the finger.
      preserveScroll(() => {
        if (sub) pullRow(id, "queue");
        else latestRef.current.onPlayNext(id);
      });
    },
    [sub, pullRow, preserveScroll],
  );

  /** Plays a row now; a sub-playlist row is copied into the room's playlist for it. */
  const playRowNow = useCallback(
    (id: string) => {
      if (sub) {
        pullRow(id, "now");
        return;
      }
      const index = latestRef.current.items.findIndex((it) => it.id === id);
      if (index >= 0) playRow(index);
    },
    [sub, pullRow, playRow],
  );

  /** "Play next / queue" swipe action: this row, or the whole selection on a selected row. */
  const swipePlayNext = useCallback(
    (id: string) => {
      if (!latestRef.current.selecting) {
        playRowNext(id);
        return;
      }
      preserveScroll(() => {
        const { items, currentId, selectedIds, onPlayNextMany, onPull } = latestRef.current;
        const paths = items.map((it) => it.source);
        const ids =
          selectedIds.has(id) && selectedIds.size > 0
            ? items.filter((i) => selectedIds.has(i.id)).map((i) => i.id)
            : [id];
        if (sub) {
          onPull?.(ids, "queue");
          onSharedSwipeOffset(0, false);
          exitSelect();
          return;
        }
        const indices = ids
          .map((rowId) => items.findIndex((it) => it.id === rowId))
          .filter((i) => i >= 0);
        const queue = isQueueAction(
          indices,
          paths,
          items.findIndex((it) => it.id === currentId),
        );
        onPlayNextMany(ids);
        if (ids.length > 1) {
          toast(queue ? `Queued ${ids.length}` : `${ids.length} play next`);
        } else {
          toast(queue ? "Queued" : "Play next");
        }
        onSharedSwipeOffset(0, false);
        exitSelect();
      });
    },
    [sub, playRowNext, preserveScroll, onSharedSwipeOffset, exitSelect],
  );

  /** "Select" swipe action: select or deselect this row only, never the whole group. */
  const swipeToggleSelect = useCallback(
    (id: string) => {
      if (!latestRef.current.selecting) enterSelect(id);
      else toggleSelect(id);
      onSharedSwipeOffset(0, false);
    },
    [enterSelect, toggleSelect, onSharedSwipeOffset],
  );

  /** Remove: the whole selection on a selected row, else the row (non-empty sections ask first). */
  const swipeRemove = useCallback(
    (id: string) => {
      preserveScroll(() => {
        const { items, selecting, selectedIds } = latestRef.current;
        if (!selecting || !selectedIds.has(id)) {
          removeRow(id);
          return;
        }
        removeRows(items.filter((it) => selectedIds.has(it.id)).map((it) => it.id));
        onSharedSwipeOffset(0, false);
      });
    },
    [removeRow, removeRows, preserveScroll, onSharedSwipeOffset],
  );

  /** Swipe lookups in flight, by action and row; a repeated swipe waits for the first. */
  const lookupsInFlight = useRef(new Set<string>());
  const runLookupOnce = useCallback((key: string, lookup: () => Promise<unknown>) => {
    const inFlight = lookupsInFlight.current;
    if (inFlight.has(key)) return;
    inFlight.add(key);
    void lookup().finally(() => inFlight.delete(key));
  }, []);

  // "openAnilist" opens the tab synchronously, within the pointer-up event,
  // so popup blockers allow it.
  const runSwipeAction = useCallback(
    (action: SwipeActionId, id: string) => {
      const { items, onAddAfterRow } = latestRef.current;
      const item = items.find((it) => it.id === id);
      if (!item) return;
      switch (action) {
        case "playNext":
          swipePlayNext(id);
          return;
        case "toggleSelect":
          swipeToggleSelect(id);
          return;
        case "remove":
          swipeRemove(id);
          return;
        case "playNow":
          playRowNow(id);
          return;
        case "openAnilist": {
          const mediaId = anilistInfoRef.current[item.source]?.mediaId;
          if (typeof mediaId === "number" && mediaId > 0) {
            openExternalSync(anilistMediaUrl(mediaId));
          }
          return;
        }
        case "addNextEpisode": {
          if (!onAddAfterRow) return;
          const episode = episodeNumberFromLabel(item.episodeLabel);
          if (episode == null) return;
          runLookupOnce(`${action}:${id}`, () =>
            addEpisodeAfter({
              source: item.source,
              onAddPath: (path) => onAddAfterRow(id, path),
            }),
          );
          return;
        }
        case "none":
          return;
      }
    },
    [swipePlayNext, swipeToggleSelect, swipeRemove, playRowNow, runLookupOnce],
  );

  const { overlayRef, cancelZoneRef, onGripPointerDown } = usePlaylistDrag({
    items,
    hiddenBy: view.hiddenBy,
    listRef,
    selection,
    onReorderMany,
    onMoveWithSections: editor.moveWithSections,
    onDropOnList,
  });
  const { zoneRef: fileDropZoneRef } = usePlaylistFileDrop({
    items,
    hiddenBy: view.hiddenBy,
    listRef,
    onDropFiles: insertFiles,
  });

  /** The rows that rate the AniList colours and order warnings: the shown list, or the sequence. */
  const toneItems = toneSequence?.items ?? items;
  const orderWarningIds = useMemo(() => episodeOrderWarningIds(toneItems), [toneItems]);
  const lines = useMemo(() => items.map((it) => it.source), [items]);
  const sections = useMemo(() => playlistSections(lines), [lines]);
  const sectionEnds = useMemo(() => findSectionEnds(lines), [lines]);
  const currentIndex = useMemo(
    () => items.findIndex((it) => it.id === currentId),
    [items, currentId],
  );
  const toneCurrentIndex = toneSequence?.currentIndex ?? currentIndex;
  const queueActions = useMemo(
    () => (sub ? lines.map(() => true) : queueActionsByRow(lines, currentIndex)),
    [sub, lines, currentIndex],
  );
  const epPositionsByMedia = useMemo(
    () =>
      anilistLoggedIn
        ? episodePositionsByMedia(toneItems, anilistInfo)
        : new Map<number, EpisodePosition[]>(),
    [toneItems, anilistInfo, anilistLoggedIn],
  );
  /** Index of a row in `toneItems`; a sub row missing from the sequence (a marker) gets none. */
  const toneIndex = (item: MediaItem, index: number) =>
    toneSequence ? toneSequence.indexBySubId.get(item.id) : index;

  if (items.length === 0) {
    return (
      <div className="m-4 flex flex-1 flex-col items-center justify-center rounded-2xl border border-dashed border-border px-6 py-16 text-center">
        <p className="text-sm font-medium">{sub ? "Sub-playlist is empty" : "Playlist is empty"}</p>
        <p className="mt-1 text-xs text-muted-foreground">
          {sub
            ? "Add entries to collect them here."
            : "Add a path or URL to start a Syncplay queue."}
        </p>
        <FileDropZone ref={fileDropZoneRef} />
      </div>
    );
  }

  const downloadItem = downloadPrompt.prompt?.item ?? null;
  const editingMarker = editing ? parsePlaylistMarker(editing.source) : null;
  const editingSection = editingMarker?.kind === "section" ? editingMarker : null;
  const currentItem = currentIndex >= 0 ? items[currentIndex] : undefined;
  const menuItem =
    currentItem && parsePlaylistMarker(currentItem.source) == null ? currentItem : null;
  const menuMissing = menuItem != null && isMissingLocal(menuItem.source);
  const menuPartial = menuItem != null && isPartialLocal(menuItem.source);
  const pullMenuIndex = pullMenu == null ? -1 : items.findIndex((it) => it.id === pullMenu.id);

  return (
    <>
      <ul ref={listRef} className="@container relative flex select-none flex-col [overflow-anchor:none]">
        {items.map((item, index) => {
          if (sectionEnds.has(index)) {
            return (
              <SectionEndRow
                key={item.id}
                index={index}
                title={item.source}
                hidden={view.hiddenBy[index] !== null}
              />
            );
          }
          const info = anilistInfo[item.source];
          const ratedAt = toneIndex(item, index);
          const epTone =
            ratedAt == null
              ? null
              : rowEpisodeTone(info, ratedAt, toneCurrentIndex, epPositionsByMedia);
          const titleTone =
            info != null ? anilistTitleTone(info.inList, info.status, info.matched) : null;
          const markEpisode = anilistLoggedIn ? markWatchedTarget(info) : null;
          const selected = selectedIds.has(item.id);
          const played = (currentIndex >= 0 && index < currentIndex) || playedIds.has(item.id);
          return (
            <PlaylistRow
              key={item.id}
              item={item}
              index={index}
              active={item.id === currentId}
              playing={playing && item.id === currentId}
              played={played}
              queued={queuedIds.has(item.id)}
              subplaylists={subplaylistMemberships.get(item.id)}
              selecting={selecting}
              selected={selected}
              onPlay={playRow}
              onRemove={removeRow}
              onEdit={setEditing}
              onFixMatch={setMappingItem}
              markWatchedEpisode={markEpisode ?? undefined}
              onMarkWatched={markRowWatched}
              onDownload={downloadPrompt.openFromMenu}
              swipeLeft={swipeLeft}
              swipeRight={swipeRight}
              queueAction={queueActions[index]}
              anilistUsername={anilistUsername}
              anilistMediaId={info?.mediaId ?? null}
              scoreMediaId={anilistLoggedIn ? scoreTarget(info) : null}
              anilistNextRedundant={anilistLoggedIn && anilistNextRedundant(info)}
              anilistNextEpisode={anilistLoggedIn ? anilistNextEpisode(info) : null}
              anilistCoverUrl={info?.coverImage ?? null}
              displayTitle={displayTitle(item.title, info?.names, anilistTitleLanguage)}
              anilistTitleToneClass={anilistLoggedIn ? titleTone : null}
              anilistEpisodeToneClass={anilistLoggedIn ? epTone : null}
              anilistEpisodeTooltip={
                anilistLoggedIn ? anilistEpisodeTooltip(info, epTone) : undefined
              }
              anilistTitleTooltip={anilistLoggedIn ? anilistTitleTooltip(info) : undefined}
              episodeOrderWarning={
                ratedAt != null && orderWarningIds.has(toneItems[ratedAt]?.id ?? "")
              }
              missingLocal={isMissingLocal(item.source)}
              sftpConfigured={sftpConfigured}
              partialLocal={isPartialLocal(item.source)}
              untrusted={isUntrusted(item.source)}
              onTrustDomain={isLocal ? trustRowDomain : undefined}
              onAddAfterRow={onAddAfterRow}
              addsAtEnd={nextEpisodeGoesToEnd(index, played, items.length)}
              onAddMarker={setMarkerAfter}
              inSection={sections[index] != null}
              hidden={view.hiddenBy[index] !== null}
              collapsed={collapsedSections.has(item.source)}
              sectionSize={view.sectionSizes.get(index) ?? 0}
              onToggleSection={toggleSection}
              onGripPointerDown={onGripPointerDown}
              onToggleSelect={toggleSelect}
              onShiftSelect={shiftSelect}
              // Only selected rows follow the shared swipe (see `useRowGestures`)
              sharedSwipeOffset={selected ? bulkSwipeOffset : 0}
              sharedSwiping={selected && bulkSwiping}
              onSharedSwipeOffset={onSharedSwipeOffset}
              onSwipeAction={runSwipeAction}
              inSubplaylist={sub}
              onPlayNext={playRowNext}
              onPullNext={pullRowNext}
              onPlayNow={playRowNow}
              moveTargets={onSendTo ? moveTargets : NO_TARGETS}
              onSendTo={sendRowTo}
              onRemoveEverywhere={onRemoveEverywhere ? removeRowEverywhere : undefined}
              onSelectionMenu={onSelectionMenu}
            />
          );
        })}
      </ul>

      {sub && pullMenu && pullMenuIndex >= 0 ? (
        <PullPopup
          key={pullMenu.id}
          point={pullMenu.point}
          row={
            listRef.current?.querySelector<HTMLElement>(
              `li[data-playlist-index="${pullMenuIndex}"]`,
            ) ?? null
          }
          onChoose={(action) => {
            setPullMenu(null);
            pullRow(items[pullMenuIndex]!.id, action);
          }}
          onClose={() => setPullMenu(null)}
        />
      ) : null}

      <DragGhost ref={overlayRef} />
      <DragCancelZone ref={cancelZoneRef} />
      <FileDropZone ref={fileDropZoneRef} />

      {markerAfter != null ? (
        <MarkerDialog
          title="Add marker"
          description="Adds an empty section with this name, or a plain separator when left empty."
          allowSeparator
          onClose={() => setMarkerAfter(null)}
          onSave={(name) => {
            const lines = items.map((it) => it.source);
            const at = markerInsertIndex(lines, markerAfter);
            const added = name.trim()
              ? editor.insertSection(name, [], at)
              : editor.insertAt(at, formatPlaylistMarker("", lines));
            if (!added) toast.error("Could not add marker");
          }}
        />
      ) : null}

      {sectionRemoval ? (
        <SectionRemovalDialog
          {...sectionRemoval}
          onRemoveMany={onRemoveMany}
          onClose={() => setSectionRemoval(null)}
        />
      ) : null}

      {editing && editingSection ? (
        <MarkerDialog
          title="Rename group"
          description="Changes the name between the brackets of the section's markers."
          allowSeparator={false}
          initialName={editingSection.name}
          saveLabel="Rename"
          onClose={() => setEditing(null)}
          onSave={(name) => {
            if (!editor.renameSection(editing.id, name)) return;
            renameCollapsedSection(editing.source, name);
            toast("Renamed");
          }}
        />
      ) : editing ? (
        <EditPathDialog
          item={editing}
          onClose={() => setEditing(null)}
          onSave={(next) => onUpdateItem(editing.id, next)}
        />
      ) : null}

      {markWatchedDialog}

      {downloadItem ? (
        <RowDownloadDialog
          key={downloadItem.id}
          item={downloadItem}
          items={items}
          editor={editor}
          onDownloadStarted={markPartial}
          onActionChosen={downloadPrompt.markActionChosen}
          onClose={downloadPrompt.close}
        />
      ) : null}

      {mappingItem ? (
        <AnilistMappingDialog source={mappingItem.source} onClose={() => setMappingItem(null)} />
      ) : null}

      {currentItemMenuTarget && menuItem
        ? createPortal(
            <CurrentItemMenu
              key={`cm-${menuItem.id}-${menuMissing ? "miss" : menuPartial ? "partial" : "ok"}`}
              item={menuItem}
              info={anilistInfo[menuItem.source]}
              title={displayTitle(
                menuItem.title,
                anilistInfo[menuItem.source]?.names,
                anilistTitleLanguage,
              )}
              anilistUsername={anilistUsername}
              anilistLoggedIn={anilistLoggedIn}
              onAddAfterRow={onAddAfterRow}
              addsAtEnd={menuItem === items.at(-1)}
              onFixMatch={setMappingItem}
              onMarkWatched={markRowWatched}
              missingLocal={menuMissing}
              partialLocal={menuPartial}
              sftpConfigured={sftpConfigured}
              onDownload={downloadPrompt.openFromMenu}
              untrusted={isUntrusted(menuItem.source)}
              onTrustDomain={isLocal ? trustRowDomain : undefined}
            />,
            currentItemMenuTarget,
          )
        : null}
    </>
  );
});

const NO_IDS: ReadonlySet<string> = new Set();
const NO_MEMBERSHIPS: ReadonlyMap<string, SubplaylistMembership[]> = new Map();

type MoveTarget = { id: string; name: string };
const NO_TARGETS: readonly MoveTarget[] = [];

/** The start marker of a sub-playlist's played section, which starts collapsed. */
function isPlayedSectionStart(line: string): boolean {
  const marker = parsePlaylistMarker(line);
  return marker?.kind === "section" && marker.name === PLAYED_SECTION;
}

const PULL_CHOICES: {
  action: PullAction;
  label: string;
  icon: ComponentType<{ className?: string }>;
}[] = [
  { action: "queue", label: "Queue", icon: ListEnd },
  { action: "next", label: "Play next", icon: ListStart },
  { action: "now", label: "Play now", icon: Play },
];

/** Lets Enter choose the first item right away; by itself the menu does this only for keyboard users. */
function focusOnMount(element: HTMLElement | null) {
  element?.focus({ preventScroll: true });
}

/**
 * What a double-click on a sub-playlist row offers, below the click:
 * how its entry gets into the room's playlist. Escape or a click outside closes it.
 */
function PullPopup({
  row,
  point,
  onChoose,
  onClose,
}: {
  row: HTMLElement | null;
  point: ClientPoint;
  onChoose: (action: PullAction) => void;
  onClose: () => void;
}) {
  if (!row) return null;
  return (
    <DropdownMenu
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      modal={false}
    >
      <PointMenuTrigger row={row} point={point} />
      <DropdownMenuContent align="start" sideOffset={4} className="w-40 min-w-0">
        {PULL_CHOICES.map(({ action, label, icon: Icon }, index) => (
          <DropdownMenuItem
            key={action}
            ref={index === 0 ? focusOnMount : undefined}
            onSelect={() => onChoose(action)}
          >
            <Icon className="size-3.5 shrink-0" />
            {label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function trustRowDomain(domain: string) {
  void trustDomain(domain).then(
    (r) => (r.ok ? toast(`Trusted ${domain}`) : toast.error(r.error)),
    () => toast.error("Could not reach the backend"),
  );
}

/**
 * Marks a row's episode watched on AniList,
 * asking first when the answer requires a choice; render `markWatchedDialog` for that.
 */
function useMarkWatched(anilistInfo: Record<string, AnilistRowInfo>) {
  /** Latest info for the handler, which stays stable for the memoized rows. */
  const anilistInfoRef = useRef(anilistInfo);
  anilistInfoRef.current = anilistInfo;
  /** Episode 1 of a show with progress awaits a choice of what happens to its dates and status. */
  const [markChoice, setMarkChoice] = useState<{
    source: string;
    episode: number;
    showTitle: string;
    progress: number;
    choices: MarkWatchedChoice[];
  } | null>(null);
  /** The backend resolves the source at click time; its answer names what it marked. */
  const markWatched = useCallback(
    async (source: string, episode: number, showTitle: string, choice?: MarkWatchedChoice) => {
      let res: AnilistMarkWatchedResult;
      try {
        res = await konkikaiApi.anilistMarkSourceWatched(source, choice);
      } catch {
        toast.error("Could not reach the backend");
        return;
      }
      if (res.ok) {
        showAnilistToast(res.toast);
        return;
      }
      if (res.error === "choice_required" && res.choices.length > 0) {
        setMarkChoice({
          source,
          episode: res.episode,
          showTitle,
          progress: res.progress,
          choices: res.choices,
        });
        return;
      }
      toast.error(markWatchedErrorMessage(res, episode));
    },
    [],
  );
  const markRowWatched = useCallback(
    (item: MediaItem) => {
      const episode = markWatchedTarget(anilistInfoRef.current[item.source]);
      if (episode != null) void markWatched(item.source, episode, item.title);
    },
    [markWatched],
  );
  const markWatchedDialog = markChoice ? (
    <MarkWatchedDialog
      showTitle={markChoice.showTitle}
      progress={markChoice.progress}
      choices={markChoice.choices}
      onChoose={(choice) =>
        void markWatched(markChoice.source, markChoice.episode, markChoice.showTitle, choice)
      }
      onClose={() => setMarkChoice(null)}
    />
  ) : null;
  return { markRowWatched, markWatchedDialog };
}

/** The episode download picker for a row of `items`, adding a chosen file below the row. */
function RowDownloadDialog({
  item,
  items,
  editor,
  onDownloadStarted,
  onActionChosen,
  onClose,
}: {
  item: MediaItem;
  items: MediaItem[];
  editor: ListEditor;
  onDownloadStarted: (name: string) => void;
  onActionChosen: () => void;
  onClose: () => void;
}) {
  return (
    <EpisodeDownloadDialog
      onDownloadStarted={onDownloadStarted}
      item={item}
      onActionChosen={onActionChosen}
      onClose={onClose}
      onAddBelow={(name) => {
        // Looked up now: the playlist may have changed while the dialog was open
        const index = items.findIndex((it) => it.id === item.id);
        if (index < 0) {
          toast.error("The playlist entry is gone");
          return;
        }
        const placed = editor.placeAt(index + 1, name);
        if (placed) toast.success(placed === "moved" ? "Moved below" : "Added below");
        else toast.error("Already in playlist");
      }}
    />
  );
}

/**
 * What the main `Playlist` does for the room's current item while a sub-playlist is shown instead:
 * the current item's menu outside the list and the download picker that opens by itself
 * when the room moves to an entry missing locally.
 */
export function CurrentItemHost({
  items,
  currentId,
  anilistUsername = "",
  anilistLoggedIn = false,
  anilistInfo,
  onAddAfterRow,
  currentItemMenuTarget,
  editor,
}: {
  /** The main playlist. */
  items: MediaItem[];
  currentId: string | null;
  anilistUsername?: string;
  anilistLoggedIn?: boolean;
  anilistInfo: Record<string, AnilistRowInfo>;
  onAddAfterRow?: (id: string, path: string) => PathAdd;
  currentItemMenuTarget?: HTMLElement | null;
  /** Editor of the main playlist. */
  editor: ListEditor;
}) {
  const { configured: sftpConfigured } = useFtpConfigured();
  const [mappingItem, setMappingItem] = useState<MediaItem | null>(null);
  const { markRowWatched, markWatchedDialog } = useMarkWatched(anilistInfo);
  const { isMissing, isPartial, markPartial } = useMissingLocalSources(items, currentId);
  const isUntrusted = useUntrustedSources(items);
  const isLocal = usePlayerStore((s) => s.isLocal);
  const anilistTitleLanguage = usePlayerStore((s) => s.anilistTitleLanguage);
  const downloadPrompt = useDownloadPrompt(items, currentId, isMissing, isPartial);

  const downloadItem = downloadPrompt.prompt?.item ?? null;
  const currentItem = items.find((it) => it.id === currentId);
  const menuItem =
    currentItem && parsePlaylistMarker(currentItem.source) == null ? currentItem : null;
  const menuMissing = menuItem != null && isMissing(menuItem.source);
  const menuPartial = menuItem != null && isPartial(menuItem.source);

  return (
    <>
      {markWatchedDialog}
      {downloadItem ? (
        <RowDownloadDialog
          key={downloadItem.id}
          item={downloadItem}
          items={items}
          editor={editor}
          onDownloadStarted={markPartial}
          onActionChosen={downloadPrompt.markActionChosen}
          onClose={downloadPrompt.close}
        />
      ) : null}
      {mappingItem ? (
        <AnilistMappingDialog source={mappingItem.source} onClose={() => setMappingItem(null)} />
      ) : null}
      {currentItemMenuTarget && menuItem
        ? createPortal(
            <CurrentItemMenu
              key={`cm-${menuItem.id}-${menuMissing ? "miss" : menuPartial ? "partial" : "ok"}`}
              item={menuItem}
              info={anilistInfo[menuItem.source]}
              title={displayTitle(
                menuItem.title,
                anilistInfo[menuItem.source]?.names,
                anilistTitleLanguage,
              )}
              anilistUsername={anilistUsername}
              anilistLoggedIn={anilistLoggedIn}
              onAddAfterRow={onAddAfterRow}
              addsAtEnd={menuItem === items.at(-1)}
              onFixMatch={setMappingItem}
              onMarkWatched={markRowWatched}
              missingLocal={menuMissing}
              partialLocal={menuPartial}
              sftpConfigured={sftpConfigured}
              onDownload={downloadPrompt.openFromMenu}
              untrusted={isUntrusted(menuItem.source)}
              onTrustDomain={isLocal ? trustRowDomain : undefined}
            />,
            currentItemMenuTarget,
          )
        : null}
    </>
  );
}

/**
 * The current item's menu outside the list, with the row menu's entries about the item
 * but none that edit the playlist (edit, remove, add marker).
 * Its props are derived like `PlaylistRow` derives those of its `RowMenu`.
 */
function CurrentItemMenu({
  item,
  info,
  title,
  anilistUsername,
  anilistLoggedIn,
  onAddAfterRow,
  addsAtEnd,
  onFixMatch,
  onMarkWatched,
  missingLocal,
  partialLocal,
  sftpConfigured,
  onDownload,
  untrusted,
  onTrustDomain,
}: {
  item: MediaItem;
  info: AnilistRowInfo | undefined;
  /** Title shown for the item: the parsed title or the matched AniList name. */
  title: string;
  anilistUsername: string;
  anilistLoggedIn: boolean;
  onAddAfterRow?: (id: string, path: string) => PathAdd;
  /** The current item is the last one, so `onAddAfterRow` adds at the end of the list. */
  addsAtEnd: boolean;
  onFixMatch: (item: MediaItem) => void;
  onMarkWatched: (item: MediaItem) => void;
  missingLocal: boolean;
  partialLocal: boolean;
  sftpConfigured: boolean;
  onDownload: (item: MediaItem) => void;
  untrusted: boolean;
  onTrustDomain?: (domain: string) => void;
}) {
  const markWatchedEpisode = anilistLoggedIn ? markWatchedTarget(info) : null;
  const scoreMediaId = anilistLoggedIn ? scoreTarget(info) : null;
  const untrustedDomain = untrusted ? domainOf(item.source) : null;
  return (
    <MediaLinksMenu
      label={item.title}
      anilistSource={item.source}
      imdbQuery={seriesTitleForAnilist(item)}
      anilistMediaId={info?.mediaId ?? null}
      anilistUsername={anilistUsername}
      afterEpisode={episodeNumberFromLabel(item.episodeLabel)}
      anilistNextRedundant={anilistLoggedIn && anilistNextRedundant(info)}
      anilistNextEpisode={anilistLoggedIn ? anilistNextEpisode(info) : null}
      onAddPath={onAddAfterRow ? (path) => onAddAfterRow(item.id, path) : undefined}
      addsAtEnd={addsAtEnd}
      onFixMatch={canMatch(item) ? () => onFixMatch(item) : undefined}
      markWatchedEpisode={markWatchedEpisode ?? undefined}
      onMarkWatched={markWatchedEpisode == null ? undefined : () => onMarkWatched(item)}
      onScore={
        scoreMediaId == null ? undefined : () => openScoreDialog({ mediaId: scoreMediaId, title })
      }
      missingLocal={missingLocal}
      sftpConfigured={sftpConfigured}
      partialLocal={partialLocal && !missingLocal}
      sourceName={item.source}
      onDownload={() => onDownload(item)}
      untrustedDomain={untrustedDomain}
      onTrustDomain={
        onTrustDomain && untrustedDomain ? () => onTrustDomain(untrustedDomain) : undefined
      }
    />
  );
}

/** Asks whether removing non-empty sections takes their rows along. */
function SectionRemovalDialog({
  ids,
  names,
  memberIds,
  onRemoveMany,
  onClose,
}: {
  ids: string[];
  names: string[];
  memberIds: string[];
  onRemoveMany: (ids: string[], message?: string) => void;
  onClose: () => void;
}) {
  const single = names.length === 1;
  const contents =
    memberIds.length === 1
      ? "1 playlist item, which is removed as well unless you keep it."
      : `${memberIds.length} playlist items, which are removed as well unless you keep them.`;
  return (
    <ConfirmDialog
      title={single ? `Remove section ${names[0]}?` : `Remove ${names.length} sections?`}
      message={single ? `It contains ${contents}` : `They contain ${contents}`}
      confirmLabel="Remove all"
      onConfirm={() =>
        onRemoveMany(
          [...ids, ...memberIds],
          single && ids.length === 1 ? `Removed section ${names[0]}` : undefined,
        )
      }
      alternativeLabel="Markers only"
      onAlternative={() => onRemoveMany(ids)}
      onClose={onClose}
    />
  );
}
