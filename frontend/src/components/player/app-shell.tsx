import { useCallback, useEffect, useMemo, useState } from "react";
import { Settings } from "lucide-react";
import { toast } from "sonner";
import { AddSheet } from "@/components/player/add-sheet/add-sheet";
import { AnilistMenu } from "@/components/player/anilist-menu";
import { ConfirmDialog } from "@/components/player/confirm-dialog";
import { ConnectionOverlay } from "@/components/player/connection-overlay";
import { DownloadsButton } from "@/components/player/downloads-button";
import { LocalRoomPanel } from "@/components/player/local-room-panel";
import { APP_MAX_WIDTH } from "@/components/player/layout";
import { NowPlaying } from "@/components/player/now-playing";
import { PlayerSwitcher } from "@/components/player/player-switcher";
import { Playlist } from "@/components/player/playlist/playlist";
import { PlaylistHeader } from "@/components/player/playlist-header";
import type { PlaylistSelectionChange } from "@/components/player/playlist/use-playlist-selection";
import { SettingsSheet } from "@/components/player/settings/settings-sheet";
import { SyncplayImportPrompt } from "@/components/player/syncplay-import-prompt";
import { TransportBar } from "@/components/player/transport-bar";
import { Button } from "@/components/ui/button";
import { konkikaiApi } from "@/lib/player/api";
import type { SettingsTabId } from "@/lib/player/settings-tabs";
import { vibrate } from "@/lib/player/feedback";
import { isQueueAction } from "@/lib/player/playlist-markers";
import { getActiveTrack } from "@/lib/player/player-runtime";
import { startPlayerBackendSync } from "@/lib/player/backend-sync";
import { usePlayerStore } from "@/lib/player/store";
import type { PlayerId } from "@/lib/player/types";
import { useAnilistAccount } from "@/lib/player/use-anilist-account";
import { useKeyboardShortcuts } from "@/lib/player/use-keyboard-shortcuts";
import { useMediaSession } from "@/lib/player/use-media-session";
import { useNotificationLog } from "@/lib/player/use-notification-log";
import { readStoredTheme, useThemeEffect } from "@/lib/player/use-theme";
import { useWakeLock } from "@/lib/player/use-wake-lock";

export function AppShell() {
  const [addOpen, setAddOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsTab, setSettingsTab] = useState<SettingsTabId>("device");
  /** Selection awaiting confirmation of its removal. */
  const [pendingDeleteIds, setPendingDeleteIds] = useState<string[] | null>(null);
  const [playlistSelecting, setPlaylistSelecting] = useState(false);
  const [playlistSelectedIds, setPlaylistSelectedIds] = useState<string[]>([]);
  const [selectionClearEpoch, setSelectionClearEpoch] = useState(0);

  const isLocal = usePlayerStore((s) => s.isLocal);
  // Also called while the sheet is open, e.g. by the "Log in" toast action, to switch tabs.
  const openSettings = useCallback((tab: SettingsTabId = "device") => {
    setSettingsTab(tab);
    setSettingsOpen(true);
  }, []);
  const openAnilistSettings = useCallback(() => openSettings("anilist"), [openSettings]);
  const anilist = useAnilistAccount({ isLocal, onLogInAgain: openAnilistSettings });
  useNotificationLog({ onLogIn: openAnilistSettings });

  const selectedPlayer = usePlayerStore((s) => s.selectedPlayer);
  const availablePlayers = usePlayerStore((s) => s.availablePlayers);
  const playlist = usePlayerStore((s) => s.playlist);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const skipSeconds = usePlayerStore((s) => s.skipSeconds);
  const theme = usePlayerStore((s) => s.theme);
  const keepAwake = usePlayerStore((s) => s.keepAwake);
  const mediaSessionReady = usePlayerStore((s) => s.mediaSessionReady);
  const mediaSessionEnabled = usePlayerStore((s) => s.mediaSessionEnabled);
  const autoplay = usePlayerStore((s) => s.autoplay);
  const showRemaining = usePlayerStore((s) => s.showRemaining);
  const players = usePlayerStore((s) => s.players);
  const backendOnline = usePlayerStore((s) => s.backendOnline);

  const selectPlayer = usePlayerStore((s) => s.selectPlayer);
  const seekAbsolute = usePlayerStore((s) => s.seekAbsolute);
  const setVolume = usePlayerStore((s) => s.setVolume);
  const toggleMute = usePlayerStore((s) => s.toggleMute);
  const setPlaylistIndex = usePlayerStore((s) => s.setPlaylistIndex);
  const playNext = usePlayerStore((s) => s.playNext);
  const playNextMany = usePlayerStore((s) => s.playNextMany);
  const removeMany = usePlayerStore((s) => s.removeMany);
  const restoreRows = usePlayerStore((s) => s.restoreRows);
  const reorderMany = usePlayerStore((s) => s.reorderMany);
  const addToPlaylist = usePlayerStore((s) => s.addToPlaylist);
  const addAfterRow = usePlayerStore((s) => s.addAfterRow);
  const updatePlaylistItem = usePlayerStore((s) => s.updatePlaylistItem);
  const setSkipSeconds = usePlayerStore((s) => s.setSkipSeconds);
  const setTheme = usePlayerStore((s) => s.setTheme);
  const setKeepAwake = usePlayerStore((s) => s.setKeepAwake);
  const setMediaSessionEnabled = usePlayerStore((s) => s.setMediaSessionEnabled);
  const setAutoplay = usePlayerStore((s) => s.setAutoplay);
  const toggleRemaining = usePlayerStore((s) => s.toggleRemaining);

  const liveRuntime = players[selectedPlayer] ?? {
    status: "Stopped" as const,
    position: 0,
    volume: 0.7,
    muted: false,
    thumbnail: undefined as string | undefined,
  };
  const track = getActiveTrack({ selectedPlayer, playlist, currentIndex, players });
  const audioRef = useMediaSession();

  useThemeEffect(theme);
  useWakeLock(keepAwake);

  useEffect(() => {
    const stored = readStoredTheme();
    if (stored !== usePlayerStore.getState().theme) setTheme(stored);
  }, [setTheme]);

  useEffect(() => {
    return startPlayerBackendSync();
  }, []);

  const clearSelection = useCallback(() => setSelectionClearEpoch((e) => e + 1), []);

  const onSelectionChange = useCallback(({ selecting, selectedIds }: PlaylistSelectionChange) => {
    setPlaylistSelecting(selecting);
    setPlaylistSelectedIds(selectedIds);
  }, []);

  const removeItems = useCallback(
    (ids: string[], message?: string) => {
      const rows = removeMany(ids);
      clearSelection();
      if (!rows) return;
      const fallback = ids.length === 1 ? "Removed from playlist" : `Removed ${ids.length} items`;
      toast(message ?? fallback, {
        action: { label: "Undo", onClick: () => restoreRows(rows) },
      });
    },
    [removeMany, restoreRows, clearSelection],
  );

  const deleteSelected = useCallback(() => {
    if (playlistSelectedIds.length === 0) return;
    if (playlistSelectedIds.length === 1) {
      removeItems(playlistSelectedIds);
      return;
    }
    setPendingDeleteIds(playlistSelectedIds);
  }, [playlistSelectedIds, removeItems]);

  useKeyboardShortcuts({
    enabled: backendOnline,
    onDeleteSelection: playlistSelecting ? deleteSelected : undefined,
  });

  const statuses = useMemo(() => {
    const out: Record<string, string> = {};
    for (const id of availablePlayers) {
      out[id] = players[id]?.status ?? "Stopped";
    }
    if (!out[selectedPlayer]) {
      out[selectedPlayer] = players[selectedPlayer]?.status ?? "Stopped";
    }
    return out;
  }, [availablePlayers, players, selectedPlayer]);

  const currentId = playlist[currentIndex]?.id ?? null;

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

  return (
    <>
      <div
        inert={!backendOnline}
        className={
          isLocal
            ? `mx-auto grid min-h-dvh w-full min-w-0 ${APP_MAX_WIDTH} grid-cols-1 md:h-dvh md:max-h-dvh md:grid-cols-12 md:overflow-hidden`
            : `mx-auto grid min-h-dvh w-full min-w-0 ${APP_MAX_WIDTH} grid-cols-1 pb-[5.75rem] md:h-dvh md:max-h-dvh md:grid-cols-12 md:overflow-hidden md:pb-0`
        }
      >
        {!isLocal ? (
          <audio ref={audioRef} className="hidden" playsInline loop preload="auto" />
        ) : null}

        <section
          className={
            isLocal
              ? "flex min-w-0 flex-col gap-6 px-4 pb-6 pt-safe md:col-span-5 xl:col-span-6 md:min-h-0 md:max-h-dvh md:overflow-hidden md:px-6 md:pb-4"
              : "flex min-w-0 flex-col gap-6 px-4 pb-6 pt-safe md:col-span-5 xl:col-span-6 md:min-h-0 md:max-h-[calc(100dvh-5.75rem)] md:overflow-hidden md:px-6 md:pb-4"
          }
        >
          <header className="flex shrink-0 items-center justify-between gap-3">
            <div className="shrink-0">
              <h1 className="text-xl font-semibold tracking-tight">konkikai</h1>
            </div>
            <div className="flex min-w-0 items-center gap-2">
              <PlayerSwitcher
                value={selectedPlayer as PlayerId}
                players={availablePlayers}
                statuses={statuses}
                onChange={selectPlayer}
              />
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
            <LocalRoomPanel />
          ) : (
            <NowPlaying
              track={track}
              thumbnail={liveRuntime.thumbnail || konkikaiApi.pendingThumb(selectedPlayer)}
              status={liveRuntime.status}
              volume={liveRuntime.volume}
              muted={liveRuntime.muted}
              showRemaining={showRemaining}
              selectedPlayer={selectedPlayer}
              onSeek={seekAbsolute}
              onVolume={setVolume}
              onToggleMute={toggleMute}
              onToggleRemaining={toggleRemaining}
            />
          )}
        </section>

        <section
          data-playlist-root
          className={
            isLocal
              ? "flex flex-col px-4 pb-4 pt-0 [overflow-anchor:none] md:col-span-7 xl:col-span-6 md:min-h-0 md:max-h-dvh md:overflow-y-auto md:overscroll-contain md:border-l md:border-border md:px-6 md:pb-4 md:pt-0"
              : "flex flex-col px-4 pb-4 pt-0 [overflow-anchor:none] md:col-span-7 xl:col-span-6 md:min-h-0 md:max-h-[calc(100dvh-5.75rem)] md:overflow-y-auto md:overscroll-contain md:border-l md:border-border md:px-6 md:pb-4 md:pt-0"
          }
        >
          <PlaylistHeader
            selecting={playlistSelecting}
            selectedIds={playlistSelectedIds}
            onAdd={() => setAddOpen(true)}
            onDeleteSelection={deleteSelected}
            onClearSelection={clearSelection}
          />
          {pendingDeleteIds ? (
            <ConfirmDialog
              title={`Remove ${pendingDeleteIds.length} items?`}
              message="The selected items are removed from the playlist."
              confirmLabel="Remove"
              onConfirm={() => removeItems(pendingDeleteIds)}
              onClose={() => setPendingDeleteIds(null)}
            />
          ) : null}
          <Playlist
            items={playlist}
            currentId={currentId}
            playing={
              (selectedPlayer === "mpv" || selectedPlayer.startsWith("mpv")) &&
              liveRuntime.status === "Playing"
            }
            onPlay={(index) => {
              setPlaylistIndex(index);
              vibrate(10);
            }}
            onPlayNext={(id) => {
              const paths = playlist.map((it) => it.source);
              const idx = playlist.findIndex((it) => it.id === id);
              const queue = isQueueAction([idx], paths, currentIndex);
              playNext(id);
              toast(queue ? "Queued" : "Play next");
            }}
            onPlayNextMany={playNextMany}
            onRemoveMany={removeItems}
            onReorderMany={reorderMany}
            selectionClearEpoch={selectionClearEpoch}
            onSelectionChange={onSelectionChange}
            onUpdateItem={(id, next) => {
              if (!next.trim()) {
                removeItems([id]);
                return;
              }
              updatePlaylistItem(id, next);
              toast("Updated");
            }}
            anilistUsername={anilist.username}
            anilistLoggedIn={anilist.loggedIn}
            onAddAfterRow={addAfterRow}
          />
        </section>

        <AddSheet
          open={addOpen}
          onOpenChange={setAddOpen}
          onAdd={(value) => addToPlaylist(value)}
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
          autoplay={autoplay}
          onTheme={setTheme}
          onSkip={setSkipSeconds}
          onKeepAwake={setKeepAwake}
          onMediaSessionEnabled={setMediaSessionEnabled}
          onAutoplay={setAutoplay}
          anilistUsername={anilist.username}
          anilistLoggedIn={anilist.loggedIn}
          anilistNotice={anilist.notice}
          onAnilistUsername={anilist.changeUsername}
          onAnilistAuthChange={anilist.applyAuthChange}
        />

        {!isLocal ? <TransportBar status={liveRuntime.status} disabled={!track} /> : null}
      </div>
      {!backendOnline ? <ConnectionOverlay /> : null}
      {isLocal ? <SyncplayImportPrompt /> : null}
    </>
  );
}
