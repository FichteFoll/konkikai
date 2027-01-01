import { useCallback, useEffect, useMemo, useState } from "react";
import { Layers, ListMusic, Loader2, Settings } from "lucide-react";
import { toast } from "sonner";
import { AddSheet } from "@/components/player/add-sheet/add-sheet";
import { AnilistMenu } from "@/components/player/anilist-menu";
import { ConfirmDialog } from "@/components/player/confirm-dialog";
import { ConnectionOverlay } from "@/components/player/connection-overlay";
import { DownloadsButton } from "@/components/player/downloads-button";
import { InfoPanel } from "@/components/player/info-panel/info-panel";
import { LocalRoomPanel } from "@/components/player/local-room-panel";
import { MediaSessionAudio } from "@/components/player/media-session-audio";
import { APP_MAX_WIDTH, WIDE_LAYOUT_QUERY } from "@/components/player/layout";
import { NowPlaying } from "@/components/player/now-playing";
import { CurrentItemHost, Playlist } from "@/components/player/playlist/playlist";
import type { MenuAnchor } from "@/components/player/menu-parts";
import { PlaylistHeader } from "@/components/player/playlist-header";
import { PlaylistSheet } from "@/components/player/playlist-sheet";
import { useAnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import type { PlaylistSelectionChange } from "@/components/player/playlist/use-playlist-selection";
import { ScoreDialog } from "@/components/player/score-dialog";
import { SettingsSheet } from "@/components/player/settings/settings-sheet";
import { SyncplayImportPrompt } from "@/components/player/syncplay-import-prompt";
import { Button } from "@/components/ui/button";
import { subplaylistSequence } from "@/lib/player/anilist-tones";
import { konkikaiApi, type PlaylistOpsResult } from "@/lib/player/api";
import type { SettingsTabId } from "@/lib/player/settings-tabs";
import { vibrate } from "@/lib/player/feedback";
import { faviconHref } from "@/lib/player/season";
import type { PlaylistOp } from "@/lib/player/list-editor";
import { grantPlaylistIndexTrust } from "@/lib/player/local-trust";
import {
  removeRows,
  reorderRows,
  restoreRows,
  type PlaylistState,
} from "@/lib/player/playlist-edits";
import { isQueueAction } from "@/lib/player/playlist-markers";
import { startPlayerBackendSync } from "@/lib/player/backend-sync";
import { usePlayerStore } from "@/lib/player/store";
import { useShownList, useSubplaylistStore } from "@/lib/player/subplaylist-store";
import {
  actionErrorText,
  entryKey,
  pullOps,
  pullOrder,
  pullPlan,
  restoreRemovedOps,
  subplaylistMemberships,
  subRowStates,
  transferIndices,
  type PullAction,
  type RemovedEntry,
  type SubplaylistMembership,
} from "@/lib/player/subplaylists";
import type { MediaItem } from "@/lib/player/types";
import { useAnilistAccount } from "@/lib/player/use-anilist-account";
import { useKeyboardShortcuts } from "@/lib/player/use-keyboard-shortcuts";
import { useNotificationLog } from "@/lib/player/use-notification-log";
import { useRoomChangeToast } from "@/lib/player/use-room-change-toast";
import { useRoomSnapshot } from "@/lib/player/use-room-snapshot";
import { readStoredTheme, useThemeEffect } from "@/lib/player/use-theme";
import { useWakeLock } from "@/lib/player/use-wake-lock";
import { useBodyScrollLock } from "@/lib/use-body-scroll-lock";
import { useEscapeKey } from "@/lib/use-escape-key";
import { useHistoryLayer } from "@/lib/use-history-layer";
import { useMediaQuery } from "@/lib/use-media-query";
import { suppressPlaylistMenuOpens } from "@/components/player/playlist/playlist-menus";

const NO_ITEMS: MediaItem[] = [];
const noop = () => {};

export function AppShell() {
  const [addOpen, setAddOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsTab, setSettingsTab] = useState<SettingsTabId>("device");
  /** Selection awaiting confirmation of its removal. */
  const [pendingDeleteIds, setPendingDeleteIds] = useState<string[] | null>(null);
  const [playlistSelecting, setPlaylistSelecting] = useState(false);
  const [playlistSelectedIds, setPlaylistSelectedIds] = useState<string[]>([]);
  /** Where a selected row was right-clicked, while the selection's menu is open there. */
  const [selectionMenuAnchor, setSelectionMenuAnchor] = useState<MenuAnchor | null>(null);
  const [selectionClearEpoch, setSelectionClearEpoch] = useState(0);
  const [itemMenuSlot, setItemMenuSlot] = useState<HTMLElement | null>(null);
  /** Whether the playlist sheet of narrow remotes is open. */
  const [playlistOpen, setPlaylistOpen] = useState(false);

  const isLocal = usePlayerStore((s) => s.isLocal);
  const wide = useMediaQuery(WIDE_LAYOUT_QUERY);
  const narrowRemote = !isLocal && !wide;
  // Also called while the sheet is open, e.g. by the "Log in" toast action, to switch tabs.
  const openSettings = useCallback((tab: SettingsTabId = "device") => {
    setSettingsTab(tab);
    setSettingsOpen(true);
  }, []);
  const openAnilistSettings = useCallback(() => openSettings("anilist"), [openSettings]);
  const anilist = useAnilistAccount({ isLocal, onLogInAgain: openAnilistSettings });
  useNotificationLog({ onLogIn: openAnilistSettings });
  // The remote UI needs the room too, to announce when the host switches it.
  const room = useRoomSnapshot(true);
  useRoomChangeToast(room, !isLocal);

  const playlist = usePlayerStore((s) => s.playlist);
  const playlistPaths = usePlayerStore((s) => s.playlistPaths);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const currentItem = usePlayerStore((s) => s.playlist[s.currentIndex] ?? null);
  const currentId = currentItem?.id ?? null;
  /** The list the playlist shows: `"main"` or a listed sub-playlist id. */
  const shownList = useShownList();
  const sub = shownList !== "main";
  // The selection belongs to the list it was made in, also when the new list is still loading.
  const [selectionList, setSelectionList] = useState(shownList);
  if (selectionList !== shownList) {
    setSelectionList(shownList);
    setPlaylistSelecting(false);
    setPlaylistSelectedIds([]);
    setSelectionMenuAnchor(null);
    setPendingDeleteIds(null);
  }
  const subItems = useSubplaylistStore((s) => (sub ? s.items[shownList] : undefined));
  const subLoading = useSubplaylistStore(
    (s) => sub && (s.items[shownList] === undefined || s.snapshot.loading.includes(shownList)),
  );
  const shownListName = useSubplaylistStore((s) =>
    sub ? (s.snapshot.lists.find((list) => list.id === shownList)?.name ?? null) : null,
  );
  const subLists = useSubplaylistStore((s) => s.snapshot.lists);
  const hasSubLists = subLists.length > 0;
  /** Where "Move to ..." and "Copy to ..." send rows: every sub-playlist but the shown one. */
  const moveTargets = useMemo(
    () => subLists.filter((list) => list.id !== shownList),
    [subLists, shownList],
  );
  // Every sub-playlist the store holds, not only the shown one,
  // so that switching tabs finds their titles and covers already looked up.
  const heldSubItems = useSubplaylistStore((s) => s.items);
  const anilistRows = useMemo(() => {
    const subRowLists = Object.values(heldSubItems);
    return subRowLists.length ? [...playlist, ...subRowLists.flat()] : playlist;
  }, [playlist, heldSubItems]);
  const anilistInfo = useAnilistRowInfo(anilistRows, anilist.loggedIn);
  /** Main variant: the sub-playlists that also hold each row's entry, by item id. */
  const mainMemberships = useMemo(() => {
    const lists = subLists.flatMap((list) => {
      const items = heldSubItems[list.id];
      return items ? [{ ...list, paths: items.map((it) => it.source) }] : [];
    });
    const byId = new Map<string, SubplaylistMembership[]>();
    subplaylistMemberships(playlistPaths, lists).forEach((memberships, i) => {
      const item = playlist[i];
      if (item && memberships.length > 0) byId.set(item.id, memberships);
    });
    return byId;
  }, [playlist, playlistPaths, subLists, heldSubItems]);
  /** Sub variant: rows waiting in the room's playlist, and the sequence rating their colours. */
  const subRows = useMemo(() => {
    if (!subItems) return null;
    const states = subRowStates(subItems.map((it) => it.source), playlistPaths, currentIndex);
    const queuedIds = new Set(subItems.filter((_, i) => states.queued[i]).map((it) => it.id));
    const playedIds = new Set(subItems.filter((_, i) => states.inPlayed[i]).map((it) => it.id));
    const mainIndexBySubId = new Map<string, number>();
    subItems.forEach((it, i) => {
      const index = states.mainIndex[i];
      if (index != null) mainIndexBySubId.set(it.id, index);
    });
    const toneSequence = subplaylistSequence({
      main: playlist,
      mainCurrentIndex: currentIndex,
      sub: subItems,
      playedIds,
      mainIndexBySubId,
    });
    return { queuedIds, playedIds, toneSequence };
  }, [subItems, playlist, playlistPaths, currentIndex]);
  const skipSeconds = usePlayerStore((s) => s.skipSeconds);
  const theme = usePlayerStore((s) => s.theme);
  const keepAwake = usePlayerStore((s) => s.keepAwake);
  const mediaSessionReady = usePlayerStore((s) => s.mediaSessionReady);
  const mediaSessionEnabled = usePlayerStore((s) => s.mediaSessionEnabled);
  const showRemaining = usePlayerStore((s) => s.showRemaining);
  const playing = usePlayerStore((s) => s.playback.status === "Playing");
  const backendOnline = usePlayerStore((s) => s.backendOnline);
  const backendStopped = usePlayerStore((s) => s.backendStopped);

  const seekAbsolute = usePlayerStore((s) => s.seekAbsolute);
  const setVolume = usePlayerStore((s) => s.setVolume);
  const toggleMute = usePlayerStore((s) => s.toggleMute);
  const setPlaylistIndex = usePlayerStore((s) => s.setPlaylistIndex);
  const playNext = usePlayerStore((s) => s.playNext);
  const playNextMany = usePlayerStore((s) => s.playNextMany);
  const mainEditor = usePlayerStore((s) => s.listEditor);
  /** Editor of the shown list; every list edit below goes through it. */
  const editor = sub ? useSubplaylistStore.getState().editorFor(shownList) : mainEditor;
  const setSkipSeconds = usePlayerStore((s) => s.setSkipSeconds);
  const setTheme = usePlayerStore((s) => s.setTheme);
  const setKeepAwake = usePlayerStore((s) => s.setKeepAwake);
  const setMediaSessionEnabled = usePlayerStore((s) => s.setMediaSessionEnabled);
  const toggleRemaining = usePlayerStore((s) => s.toggleRemaining);

  useThemeEffect(theme);
  useWakeLock(keepAwake);

  useEffect(() => {
    const stored = readStoredTheme();
    if (stored !== usePlayerStore.getState().theme) setTheme(stored);
  }, [setTheme]);

  useEffect(() => {
    return startPlayerBackendSync();
  }, []);

  useEffect(() => {
    document.title = isLocal ? "konkikai" : "konkikai remote";
  }, [isLocal]);

  const clearSelection = useCallback(() => setSelectionClearEpoch((e) => e + 1), []);

  const closePlaylist = useCallback(() => {
    // Before the sheet uncovers the now-playing … control: block trailing events from
    // the back gesture so they cannot open that menu (Firefox mobile).
    suppressPlaylistMenuOpens();
    setPlaylistOpen(false);
    clearSelection();
  }, [clearSelection]);

  useEffect(() => {
    if (wide) setPlaylistOpen(false);
  }, [wide]);

  // Here rather than in `PlaylistSheet`, which unmounts when the layout widens:
  // the history layer has to see the sheet close to remove its entry.
  const sheetOpen = playlistOpen && narrowRemote;
  useHistoryLayer(sheetOpen, closePlaylist);
  useEscapeKey(closePlaylist, sheetOpen);
  // Cancel multi-select before the sheet (or any older layer) reacts to Escape.
  useEscapeKey(clearSelection, playlistSelecting);
  useBodyScrollLock(sheetOpen);

  // The filter shortcut (Ctrl/Cmd+F) also opens the closed sheet.
  const playlistFilterFocusEpoch = usePlayerStore((s) => s.playlistFilterFocusEpoch);
  const [seenFilterFocusEpoch, setSeenFilterFocusEpoch] = useState(playlistFilterFocusEpoch);
  if (seenFilterFocusEpoch !== playlistFilterFocusEpoch) {
    setSeenFilterFocusEpoch(playlistFilterFocusEpoch);
    if (narrowRemote) setPlaylistOpen(true);
  }

  const onSelectionChange = useCallback(({ selecting, selectedIds }: PlaylistSelectionChange) => {
    setPlaylistSelecting(selecting);
    setPlaylistSelectedIds(selectedIds);
    if (!selecting) setSelectionMenuAnchor(null);
  }, []);

  const removeItems = useCallback(
    (ids: string[], message?: string) => {
      const rows = editor.removeMany(ids);
      clearSelection();
      if (!rows) return;
      const fallback = ids.length === 1 ? "Removed from playlist" : `Removed ${ids.length} items`;
      toast(message ?? fallback, {
        action: { label: "Undo", onClick: () => editor.restoreRows(rows) },
      });
    },
    [editor, clearSelection],
  );

  const deleteSelected = useCallback(() => {
    if (playlistSelectedIds.length === 0) return;
    if (playlistSelectedIds.length === 1) {
      removeItems(playlistSelectedIds);
      return;
    }
    setPendingDeleteIds(playlistSelectedIds);
  }, [playlistSelectedIds, removeItems]);

  const onPlay = useCallback(
    (index: number) => {
      setPlaylistIndex(index);
      vibrate(10);
    },
    [setPlaylistIndex],
  );

  const onPlayNext = useCallback(
    (id: string) => {
      const { playlist: items, currentIndex } = usePlayerStore.getState();
      const paths = items.map((it) => it.source);
      const idx = items.findIndex((it) => it.id === id);
      const queue = isQueueAction([idx], paths, currentIndex);
      playNext(id);
      toast(queue ? "Queued" : "Play next");
    },
    [playNext],
  );

  /** Sub variant: copy rows into the room's playlist. */
  const pullRows = useCallback(
    (ids: string[], action: PullAction) =>
      pullIntoMain(entryRows(subListState(shownList), ids).paths, action),
    [shownList],
  );

  /** "Move to ..." or, with `copy`, "Copy to ...": rows of the shown list into sub-playlist `to`. */
  const sendRowsToList = useCallback(
    (ids: string[], to: string, copy: boolean) => {
      if (copy) copyToList(shownList, ids, to);
      else moveToList(shownList, ids, to);
      clearSelection();
    },
    [shownList, clearSelection],
  );

  const dropRowsOnList = useCallback(
    (ids: string[], to: string) => {
      dropOnList(shownList, ids, to);
      clearSelection();
    },
    [shownList, clearSelection],
  );

  const removeRowsEverywhere = useCallback(
    (ids: string[]) => {
      removeEverywhere(ids);
      clearSelection();
    },
    [clearSelection],
  );

  const onUpdateItem = useCallback(
    (id: string, next: string) => {
      if (!next.trim()) {
        removeItems([id]);
        return;
      }
      editor.updateItem(id, next);
      toast("Updated");
    },
    [removeItems, editor],
  );

  useKeyboardShortcuts({
    enabled: backendOnline,
    onDeleteSelection: playlistSelecting ? deleteSelected : undefined,
  });

  // Prevent Chromium/Edge from navigating when a video file is dropped on the page.
  // Capture phase so we still win if something lower stops propagation.
  useEffect(() => {
    const block = (e: DragEvent) => {
      const types = e.dataTransfer?.types;
      if (types && Array.from(types as ArrayLike<string>).includes("Files")) {
        e.preventDefault();
      }
    };
    window.addEventListener("dragover", block, true);
    window.addEventListener("drop", block, true);
    return () => {
      window.removeEventListener("dragover", block, true);
      window.removeEventListener("drop", block, true);
    };
  }, []);

  const shownItems = sub ? (subItems ?? NO_ITEMS) : playlist;
  const shownListLabel = sub ? (shownListName ?? "the sub-playlist") : "the playlist";
  const playlistContent = (
    <>
      <PlaylistHeader
        selecting={playlistSelecting}
        selectedIds={playlistSelectedIds}
        onAdd={() => setAddOpen(true)}
        onDeleteSelection={deleteSelected}
        onClearSelection={clearSelection}
        onCollapse={narrowRemote ? closePlaylist : undefined}
        active={narrowRemote ? playlistOpen : true}
        titleNames={anilistInfo}
        items={shownItems}
        sub={sub}
        editor={editor}
        onPlaySelectionNext={
          sub
            ? () => {
                pullRows(playlistSelectedIds, "queue");
                clearSelection();
              }
            : undefined
        }
        moveTargets={moveTargets}
        onSendSelection={(to, copy) => sendRowsToList(playlistSelectedIds, to, copy)}
        onRemoveSelectionEverywhere={
          !sub && playlistSelectedIds.some((id) => mainMemberships.has(id))
            ? () => removeRowsEverywhere(playlistSelectedIds)
            : undefined
        }
        selectionMenuAnchor={selectionMenuAnchor}
        onSelectionMenuClose={() => setSelectionMenuAnchor(null)}
      />
      {pendingDeleteIds ? (
        <ConfirmDialog
          title={`Remove ${pendingDeleteIds.length} items?`}
          message={`The selected items are removed from ${shownListLabel}.`}
          confirmLabel="Remove"
          onConfirm={() => removeItems(pendingDeleteIds)}
          onClose={() => setPendingDeleteIds(null)}
        />
      ) : null}
      {sub ? (
        <CurrentItemHost
          items={playlist}
          currentId={currentId}
          anilistUsername={anilist.username}
          anilistLoggedIn={anilist.loggedIn}
          anilistInfo={anilistInfo}
          currentItemMenuTarget={itemMenuSlot}
          onAddAfterRow={mainEditor.addAfterRow}
          editor={mainEditor}
        />
      ) : null}
      {sub && subLoading ? (
        <div className="flex flex-1 items-center justify-center py-16" role="status">
          <Loader2 className="size-6 animate-spin text-muted-foreground" aria-hidden />
          <span className="sr-only">Loading the sub-playlist</span>
        </div>
      ) : sub ? (
        <Playlist
          // A list of its own: selection, dialogs and collapsed sections start afresh.
          key={shownList}
          variant="sub"
          items={shownItems}
          currentId={null}
          playing={false}
          onPlay={noop}
          onPlayNext={noop}
          onPlayNextMany={noop}
          onPull={pullRows}
          moveTargets={moveTargets}
          onSendTo={sendRowsToList}
          onDropOnList={dropRowsOnList}
          onRemoveMany={removeItems}
          onReorderMany={editor.reorderMany}
          selectionClearEpoch={selectionClearEpoch}
          onSelectionChange={onSelectionChange}
          onSelectionMenu={setSelectionMenuAnchor}
          onUpdateItem={onUpdateItem}
          anilistUsername={anilist.username}
          anilistLoggedIn={anilist.loggedIn}
          anilistInfo={anilistInfo}
          onAddAfterRow={editor.addAfterRow}
          editor={editor}
          queuedIds={subRows?.queuedIds}
          playedIds={subRows?.playedIds}
          toneSequence={subRows?.toneSequence}
        />
      ) : (
        <Playlist
          items={playlist}
          currentId={currentId}
          playing={playing}
          onPlay={onPlay}
          onPlayNext={onPlayNext}
          onPlayNextMany={playNextMany}
          onRemoveMany={removeItems}
          onReorderMany={editor.reorderMany}
          selectionClearEpoch={selectionClearEpoch}
          onSelectionChange={onSelectionChange}
          onSelectionMenu={setSelectionMenuAnchor}
          onUpdateItem={onUpdateItem}
          anilistUsername={anilist.username}
          anilistLoggedIn={anilist.loggedIn}
          anilistInfo={anilistInfo}
          currentItemMenuTarget={itemMenuSlot}
          onAddAfterRow={editor.addAfterRow}
          editor={editor}
          moveTargets={moveTargets}
          onSendTo={sendRowsToList}
          onRemoveEverywhere={hasSubLists ? removeRowsEverywhere : undefined}
          onDropOnList={hasSubLists ? dropRowsOnList : undefined}
          subplaylistMemberships={mainMemberships}
        />
      )}
    </>
  );

  return (
    <>
      <div
        inert={!backendOnline}
        className={
          isLocal
            ? `mx-auto grid min-h-dvh w-full min-w-0 ${APP_MAX_WIDTH} grid-cols-1 md:h-dvh md:max-h-dvh md:grid-cols-12 md:grid-rows-[auto_minmax(0,1fr)] md:overflow-hidden`
            : `mx-auto grid min-h-dvh w-full min-w-0 ${APP_MAX_WIDTH} grid-cols-1 md:h-dvh md:max-h-dvh md:grid-cols-12 md:overflow-hidden`
        }
      >
        <MediaSessionAudio />

        <section
          className={
            isLocal
              ? "flex min-w-0 flex-col gap-6 px-4 pb-6 pt-safe md:col-span-5 xl:col-span-6 md:px-6 md:pb-4"
              : wide
                ? "flex min-w-0 flex-col gap-6 px-4 pb-6 pt-safe md:col-span-5 xl:col-span-6 md:min-h-0 md:max-h-dvh md:overflow-y-auto md:px-6 md:pb-4"
                : "flex min-h-dvh min-w-0 flex-col gap-6 px-4 pt-safe"
          }
        >
          <header className="flex shrink-0 items-center justify-between gap-3">
            <div className="flex shrink-0 items-center gap-2.5">
              <img src={faviconHref(new Date())} alt="" className="size-7 shrink-0" />
              {/* Zen Kaku Gothic New sits low in its line box; the lift centres the lowercase title on the wheel. */}
              <h1 className="-translate-y-0.5 text-xl font-black tracking-tight">konkikai</h1>
            </div>
            <div className="flex min-w-0 items-center gap-2">
              <AnilistMenu
                loggedIn={anilist.loggedIn}
                username={anilist.accountName}
                sync={anilist.syncState}
                watchEnabled={anilist.watchEnabled}
                isLocal={isLocal}
                notice={anilist.notice}
                onAuthChange={anilist.applyAuthChange}
                onChanged={() => void anilist.refresh()}
                onOpenSettings={openAnilistSettings}
              />
              <DownloadsButton />
              <Button
                type="button"
                variant="secondary"
                size="icon"
                className="shrink-0"
                aria-label="Settings"
                onClick={() => openSettings()}
              >
                <Settings className="size-4" />
              </Button>
            </div>
          </header>

          {isLocal ? (
            <LocalRoomPanel
              room={room}
              anilistInfo={anilistInfo}
              anilistLoggedIn={anilist.loggedIn}
            />
          ) : wide ? (
            <NowPlaying
              layout="wide"
              anilistInfo={anilistInfo}
              anilistLoggedIn={anilist.loggedIn}
              infoPanel={
                <InfoPanel
                  layout="wide"
                  anilistInfo={anilistInfo}
                  anilistLoggedIn={anilist.loggedIn}
                />
              }
              onMenuSlot={setItemMenuSlot}
              showRemaining={showRemaining}
              onSeek={seekAbsolute}
              onVolume={setVolume}
              onToggleMute={toggleMute}
              onToggleRemaining={toggleRemaining}
            />
          ) : (
            <NowPlaying
              layout="narrow"
              anilistInfo={anilistInfo}
              anilistLoggedIn={anilist.loggedIn}
              className="flex-1"
              infoPanel={
                <InfoPanel
                  layout="narrow"
                  anilistInfo={anilistInfo}
                  anilistLoggedIn={anilist.loggedIn}
                />
              }
              onMenuSlot={setItemMenuSlot}
              showRemaining={showRemaining}
              onSeek={seekAbsolute}
              onVolume={setVolume}
              onToggleMute={toggleMute}
              onToggleRemaining={toggleRemaining}
              volumeAccessory={
                <PlaylistButton
                  count={playlist.length}
                  expanded={playlistOpen}
                  onOpen={() => setPlaylistOpen(true)}
                />
              }
            />
          )}
        </section>

        {narrowRemote ? (
          <PlaylistSheet open={playlistOpen} onClose={closePlaylist}>
            {playlistContent}
          </PlaylistSheet>
        ) : (
          <section
            data-playlist-root
            className={
              isLocal
                ? "flex flex-col pb-4 [overflow-anchor:none] md:col-span-7 xl:col-span-6 md:col-start-6 xl:col-start-7 md:row-span-2 md:row-start-1 md:min-h-0 md:max-h-dvh md:overflow-y-auto md:overscroll-contain md:border-l md:border-border md:pb-4"
                : "flex flex-col pb-4 [overflow-anchor:none] md:col-span-7 xl:col-span-6 md:min-h-0 md:max-h-dvh md:overflow-y-auto md:overscroll-contain md:border-l md:border-border md:pb-4"
            }
          >
            {playlistContent}
          </section>
        )}

        {isLocal ? (
          // Last in single-column mode, where the playlist matters more;
          // below the room panel in the left column otherwise.
          <section className="flex min-w-0 flex-col px-4 pb-6 md:col-span-5 xl:col-span-6 md:col-start-1 md:row-start-2 md:min-h-0 md:overflow-hidden md:px-6 md:pb-4">
            <InfoPanel layout="host" anilistInfo={anilistInfo} anilistLoggedIn={anilist.loggedIn} />
          </section>
        ) : null}

        <AddSheet
          open={addOpen}
          onOpenChange={setAddOpen}
          onAdd={(value) => editor.add(value)}
          targetName={sub ? (shownListName ?? "sub-playlist") : null}
          onPullIntoRoom={sub ? (paths) => pullIntoMain(paths, "queue", true) : undefined}
          anilistUsername={anilist.username}
          anilistLoggedIn={anilist.loggedIn}
          anilistAccountName={anilist.accountName}
          anilistAccountStatus={anilist.accountStatus}
          onAnilistRetry={() => void anilist.refresh()}
        />
        <SettingsSheet
          open={settingsOpen}
          onOpenChange={setSettingsOpen}
          tab={settingsTab}
          onTabChange={setSettingsTab}
          theme={theme}
          skipSeconds={skipSeconds}
          keepAwake={keepAwake}
          mediaSessionEnabled={mediaSessionEnabled}
          mediaSessionReady={mediaSessionReady}
          onTheme={setTheme}
          onSkip={setSkipSeconds}
          onKeepAwake={setKeepAwake}
          onMediaSessionEnabled={setMediaSessionEnabled}
          anilistUsername={anilist.username}
          anilistLoggedIn={anilist.loggedIn}
          anilistNotice={anilist.notice}
          onAnilistUsername={anilist.changeUsername}
          onAnilistAuthChange={anilist.applyAuthChange}
        />
      </div>
      {!backendOnline ? <ConnectionOverlay stopped={backendStopped} isLocal={isLocal} /> : null}
      {isLocal ? <SyncplayImportPrompt /> : null}
      <ScoreDialog />
    </>
  );
}

/** Opens the playlist sheet of narrow remotes, from the end of the volume row. */
function PlaylistButton({
  count,
  expanded,
  onOpen,
}: {
  count: number;
  expanded: boolean;
  onOpen: () => void;
}) {
  const subCount = useSubplaylistStore((s) => s.snapshot.lists.length);
  const subLabel =
    subCount > 0 ? `${subCount} sub-playlist${subCount === 1 ? "" : "s"}` : null;
  return (
    <Button
      type="button"
      variant="secondary"
      size="sm"
      className="shrink-0"
      aria-label={subLabel ? `Open playlist, ${subLabel}` : "Open playlist"}
      title={subLabel ? `Playlist and ${subLabel}` : "Playlist"}
      aria-haspopup="dialog"
      aria-expanded={expanded}
      onClick={onOpen}
    >
      <ListMusic className="size-4" />
      <span className="font-mono text-xs tabular-nums opacity-70">{count}</span>
      {subLabel ? (
        <>
          <span aria-hidden="true" className="h-3.5 w-px bg-current opacity-25" />
          <Layers className="size-3.5" />
          <span className="font-mono text-xs tabular-nums opacity-70">{subCount}</span>
        </>
      ) : null}
    </Button>
  );
}

/** Name of sub-playlist `id` for the toasts. */
function listName(id: string): string {
  const list = useSubplaylistStore.getState().snapshot.lists.find((l) => l.id === id);
  return list?.name ?? "the sub-playlist";
}

/** Sub-playlist `id` as the playlist edits take it; nothing in it plays. */
function subListState(id: string): PlaylistState {
  const playlist = useSubplaylistStore.getState().items[id] ?? [];
  return { playlist, playlistPaths: playlist.map((item) => item.source), currentIndex: -1 };
}

/** The rows `ids` of `state` that are entries, not markers, in list order. */
function entryRows(state: PlaylistState, ids: readonly string[]) {
  const idSet = new Set(ids);
  const rows = state.playlist.flatMap((item, i) => {
    const path = state.playlistPaths[i]!;
    return idSet.has(item.id) && entryKey(path) !== null ? [{ id: item.id, path }] : [];
  });
  return { ids: rows.map((row) => row.id), paths: rows.map((row) => row.path) };
}

/** The rows `ids` of `state` that "Move to ..." and "Copy to ..." take, see `transferIndices`. */
function transferRows(state: PlaylistState, ids: readonly string[]) {
  const idSet = new Set(ids);
  const selected = new Set(state.playlist.flatMap((item, i) => (idSet.has(item.id) ? [i] : [])));
  const indices = transferIndices(state.playlistPaths, selected);
  return {
    ids: indices.map((i) => state.playlist[i]!.id),
    paths: indices.map((i) => state.playlistPaths[i]!),
  };
}

/** Shows the main playlist as `next` until the server's answer, like the main editor does. */
function setMainOptimistic(next: PlaylistState): void {
  if (next.currentIndex !== usePlayerStore.getState().currentIndex) {
    grantPlaylistIndexTrust(next.currentIndex);
  }
  usePlayerStore.setState(next);
}

/** Op kinds that write sub-playlists besides the list they are sent for. */
const CROSS_LIST_OPS = new Set(["send_back", "move_to", "copy_to", "remove_everywhere"]);

/** Whether `ops` write a sub-playlist, not only the room's playlist. */
function touchesSubLists(ops: PlaylistOp[]): boolean {
  return ops.some(
    (op) => (op.list != null && op.list !== "main") || CROSS_LIST_OPS.has(String(op.op)),
  );
}

/**
 * Sends playlist ops that may span lists. On an error answer or none at all it says why,
 * reloads every list the ops changed optimistically, and returns null:
 * a refused request changes nothing on the server, so no update would restore them.
 */
async function sendListOps(ops: PlaylistOp[]): Promise<PlaylistOpsResult | null> {
  const subLists = touchesSubLists(ops);
  try {
    const res = await konkikaiApi.applyPlaylistOpsResult(ops);
    if (!res.error) return res;
    toast.error(
      subLists ? actionErrorText(res.error) : `The playlist change failed (${res.error})`,
    );
  } catch {
    toast.error("Could not reach the backend");
  }
  void usePlayerStore.getState().refreshPlaylist();
  if (subLists) {
    void konkikaiApi.subplaylists().then(
      (data) => useSubplaylistStore.getState().applySnapshot(data),
      () => undefined,
    );
  }
  return null;
}

/**
 * Copies sub-playlist entries into the room's playlist, moving the copies it already holds,
 * and says where they went. "Play now" places them next and then plays the first.
 */
function pullIntoMain(paths: readonly string[], action: PullAction, quiet = false): void {
  const state = usePlayerStore.getState();
  const mode = action === "now" ? "next" : action;
  const plan = pullPlan(paths, state.playlistPaths, state.currentIndex, mode);
  const ops = pullOps(plan);
  if (ops.length === 0) {
    if (!quiet) toast(paths.length === 1 ? "Already playing" : "Nothing to add");
    return;
  }
  setMainOptimistic(reorderRows(state, pullOrder(state.playlistPaths, plan)));
  const sent = sendListOps(ops);
  vibrate(10);
  if (action === "now") {
    const first = plan.move[0] ?? plan.add[0]!;
    void sent.then((res) => {
      const index = res?.playlist?.indexOf(first) ?? -1;
      if (index >= 0) usePlayerStore.getState().setPlaylistIndex(index);
    });
    return;
  }
  if (quiet) return;
  const queue = mode === "queue";
  const count = plan.add.length + plan.move.length;
  if (count === 1) toast(queue ? "Queued" : "Play next");
  else toast(queue ? `Queued ${count}` : `${count} play next`);
}

/** Appends the sub-playlist entries the room's playlist lacks to its end. */
function appendToMain(paths: readonly string[]): void {
  const state = usePlayerStore.getState();
  const { add } = pullPlan(paths, state.playlistPaths, state.currentIndex, "queue");
  if (add.length === 0) {
    toast("Already in the room's playlist");
    return;
  }
  setMainOptimistic(reorderRows(state, [...state.playlistPaths.keys(), ...add]));
  void sendListOps([{ op: "add", paths: add }]);
  toast(
    add.length === 1
      ? "Added to the room's playlist"
      : `Added ${add.length} items to the room's playlist`,
  );
}

/**
 * Moves rows of list `from` into sub-playlist `to`, which gets the entries it lacks:
 * from the main playlist a send-back, from another sub-playlist a move.
 * A section goes along with its rows.
 */
function moveToList(from: string, ids: readonly string[], to: string): void {
  if (from === to) return;
  const state = from === "main" ? usePlayerStore.getState() : subListState(from);
  const rows = transferRows(state, ids);
  const removal = removeRows(state, rows.ids);
  if (!removal) return;
  if (from === "main") {
    setMainOptimistic(removal.next);
  } else {
    useSubplaylistStore.setState((s) => ({ items: { ...s.items, [from]: removal.next.playlist } }));
  }
  const { paths } = rows;
  const op =
    from === "main" ? { op: "send_back", to, paths } : { op: "move_to", to, paths, list: from };
  void sendListOps([op]).then((res) => {
    if (res) toast(`Moved to ${listName(to)}`);
  });
}

/** Copies rows of list `from` into sub-playlist `to`, which gets the entries it lacks. */
function copyToList(from: string, ids: readonly string[], to: string): void {
  if (from === to) return;
  const state = from === "main" ? usePlayerStore.getState() : subListState(from);
  const { paths } = transferRows(state, ids);
  if (paths.length === 0) return;
  const op = from === "main" ? { op: "copy_to", to, paths } : { op: "copy_to", to, paths, list: from };
  void sendListOps([op]).then((res) => {
    if (res) toast(`Copied to ${listName(to)}`);
  });
}

/**
 * Removes main playlist rows there and every entry with the same key from the sub-playlists.
 * Its toast's "Undo" puts each back at its former position.
 */
function removeEverywhere(ids: readonly string[]): void {
  const removal = removeRows(usePlayerStore.getState(), [...ids]);
  if (!removal) return;
  setMainOptimistic(removal.next);
  void sendListOps([{ op: "remove_everywhere", paths: removal.removed }]).then((res) => {
    if (!res) return;
    const removed = res.removed ?? [];
    toast("Removed everywhere", {
      action: { label: "Undo", onClick: () => restoreEverywhere(removed) },
    });
  });
}

function restoreEverywhere(removed: readonly RemovedEntry[]): void {
  const mainRows = removed.filter((entry) => entry.list === "main");
  const restore = restoreRows(usePlayerStore.getState(), mainRows);
  if (restore) setMainOptimistic(restore.next);
  void sendListOps(restoreRemovedOps(removed));
}

/** Rows of list `from` dropped on the tab of list `to`, appended there. */
function dropOnList(from: string, ids: readonly string[], to: string): void {
  if (from === to) return;
  if (to === "main") {
    appendToMain(entryRows(subListState(from), ids).paths);
    return;
  }
  moveToList(from, ids, to);
}
