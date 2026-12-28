import { useRef, type RefObject } from "react";
import { Sheet } from "@/components/ui/sheet";
import { AudioSettingsPanel } from "@/components/player/audio-settings";
import { AnilistTab } from "@/components/player/settings/anilist-tab";
import { DeviceTab } from "@/components/player/settings/device-tab";
import { LibraryTab } from "@/components/player/settings/library-tab";
import { PlaybackTab } from "@/components/player/settings/playback-tab";
import { RoomTab } from "@/components/player/settings/room-tab";
import { TabbedSheetContent } from "@/components/player/tabbed-sheet";
import type { AnilistNotice } from "@/lib/player/api";
import { settingsTabs, type SettingsTabId } from "@/lib/player/settings-tabs";
import { usePlayerStore } from "@/lib/player/store";
import type { SkipSeconds, ThemePreference } from "@/lib/player/types";

type SettingsSheetProps = {
  onOpenChange: (open: boolean) => void;
  theme: ThemePreference;
  skipSeconds: SkipSeconds;
  keepAwake: boolean;
  mediaSessionEnabled: boolean;
  mediaSessionReady: boolean;
  onTheme: (theme: ThemePreference) => void;
  onSkip: (value: SkipSeconds) => void;
  onKeepAwake: (value: boolean) => void;
  onMediaSessionEnabled: (value: boolean) => void;
  anilistUsername: string;
  anilistLoggedIn?: boolean;
  /** Why this browser's AniList login was dropped by the server. */
  anilistNotice?: AnilistNotice | null;
  onAnilistUsername: (value: string) => void;
  /** Notify parent when this device's AniList session changes. */
  onAnilistAuthChange?: (state: { loggedIn: boolean; username?: string }) => void;
  /**
   * The shown tab, owned by the caller so that a request to open a tab
   * (such as the AniList "Log in" toast action) also works while the sheet is open.
   */
  tab: SettingsTabId;
  onTabChange: (tab: SettingsTabId) => void;
};

/** Blurs the focused field inside `root`, so that it saves while it is still mounted. */
function blurFocusWithin(root: HTMLElement | null) {
  const focused = document.activeElement;
  if (root && focused instanceof HTMLElement && root.contains(focused)) focused.blur();
}

export function SettingsSheet({
  open,
  onOpenChange,
  ...props
}: SettingsSheetProps & { open: boolean }) {
  const rootRef = useRef<HTMLDivElement>(null);

  const changeOpen = (next: boolean) => {
    if (!next) blurFocusWithin(rootRef.current);
    onOpenChange(next);
  };

  return (
    <Sheet open={open} onOpenChange={changeOpen}>
      {/* Mounted only while open, so every open loads afresh. */}
      <SettingsBody rootRef={rootRef} onClose={() => changeOpen(false)} {...props} />
    </Sheet>
  );
}

function SettingsBody({
  rootRef,
  onClose,
  tab: requested,
  onTabChange,
  ...props
}: Omit<SettingsSheetProps, "onOpenChange"> & {
  rootRef: RefObject<HTMLDivElement | null>;
  onClose: () => void;
}) {
  const isLocal = usePlayerStore((s) => s.isLocal);
  const hostPlatform = usePlayerStore((s) => s.hostPlatform);
  const tabs = settingsTabs({ isLocal, hostPlatform });
  const active = tabs.find((tab) => tab.id === requested) ?? tabs[0];

  const select = (id: SettingsTabId) => {
    blurFocusWithin(rootRef.current);
    onTabChange(id);
  };

  return (
    <TabbedSheetContent
      title="Settings"
      closeLabel="Close settings"
      tabsLabel="Settings sections"
      tabs={tabs}
      active={active.id}
      onSelect={select}
      onClose={onClose}
      rootRef={rootRef}
    >
      <p className="text-xs text-muted-foreground">{active.caption}</p>
      <div className="mt-1 divide-y divide-border/60">
        <ActiveTab id={active.id} {...props} />
      </div>
    </TabbedSheetContent>
  );
}

function ActiveTab({
  id,
  theme,
  skipSeconds,
  keepAwake,
  mediaSessionEnabled,
  mediaSessionReady,
  anilistUsername,
  anilistLoggedIn = false,
  anilistNotice = null,
  onTheme,
  onSkip,
  onKeepAwake,
  onMediaSessionEnabled,
  onAnilistUsername,
  onAnilistAuthChange,
}: Omit<SettingsSheetProps, "onOpenChange" | "tab" | "onTabChange"> & { id: SettingsTabId }) {
  switch (id) {
    case "device":
      return (
        <DeviceTab
          theme={theme}
          skipSeconds={skipSeconds}
          keepAwake={keepAwake}
          mediaSessionEnabled={mediaSessionEnabled}
          mediaSessionReady={mediaSessionReady}
          onTheme={onTheme}
          onSkip={onSkip}
          onKeepAwake={onKeepAwake}
          onMediaSessionEnabled={onMediaSessionEnabled}
        />
      );
    case "room":
      return <RoomTab />;
    case "library":
      return <LibraryTab />;
    case "playback":
      return <PlaybackTab />;
    case "anilist":
      return (
        <AnilistTab
          username={anilistUsername}
          loggedIn={anilistLoggedIn}
          notice={anilistNotice}
          onUsername={onAnilistUsername}
          onAuthChange={onAnilistAuthChange}
        />
      );
    case "audio":
      return (
        <div className="py-3">
          <AudioSettingsPanel active />
        </div>
      );
  }
}
