import { useId, useRef, type KeyboardEvent, type RefObject } from "react";
import { X } from "lucide-react";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { AudioSettingsPanel } from "@/components/player/audio-settings";
import { APP_MAX_WIDTH } from "@/components/player/layout";
import { AnilistTab } from "@/components/player/settings/anilist-tab";
import { DeviceTab } from "@/components/player/settings/device-tab";
import { LibraryTab } from "@/components/player/settings/library-tab";
import { RoomTab } from "@/components/player/settings/room-tab";
import type { AnilistNotice } from "@/lib/player/api";
import { settingsTabs, type SettingsTabId } from "@/lib/player/settings-tabs";
import { usePlayerStore } from "@/lib/player/store";
import type { SkipSeconds, ThemePreference } from "@/lib/player/types";
import { cn } from "@/lib/utils";

type SettingsSheetProps = {
  onOpenChange: (open: boolean) => void;
  theme: ThemePreference;
  skipSeconds: SkipSeconds;
  keepAwake: boolean;
  mediaSessionEnabled: boolean;
  mediaSessionReady: boolean;
  /** Shared server setting: Syncplay room autoplay. */
  autoplay: boolean;
  onTheme: (theme: ThemePreference) => void;
  onSkip: (value: SkipSeconds) => void;
  onKeepAwake: (value: boolean) => void;
  onMediaSessionEnabled: (value: boolean) => void;
  onAutoplay: (value: boolean) => void;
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

const ARROW_STEPS: Record<string, number> = {
  ArrowRight: 1,
  ArrowDown: 1,
  ArrowLeft: -1,
  ArrowUp: -1,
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
      <SheetContent
        side="bottom"
        className={cn(
          "mx-auto flex h-[85dvh] flex-col overflow-hidden p-0 pt-3 pb-safe md:h-[75dvh] min-[72rem]:max-xl:border-x min-[96rem]:border-x",
          APP_MAX_WIDTH,
        )}
      >
        {/* Mounted only while open, so every open loads afresh. */}
        <SettingsBody rootRef={rootRef} onClose={() => changeOpen(false)} {...props} />
      </SheetContent>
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
  const tabs = settingsTabs(isLocal);
  const active = tabs.find((tab) => tab.id === requested) ?? tabs[0];
  const tabRefs = useRef(new Map<SettingsTabId, HTMLButtonElement>());
  const baseId = useId();
  const tabId = (id: SettingsTabId) => `${baseId}-tab-${id}`;
  const panelId = `${baseId}-panel`;

  const select = (id: SettingsTabId) => {
    if (id === active.id) return;
    blurFocusWithin(rootRef.current);
    onTabChange(id);
  };

  const onTabKeyDown = (event: KeyboardEvent) => {
    const step = ARROW_STEPS[event.key];
    if (!step) return;
    event.preventDefault();
    const index = tabs.findIndex((tab) => tab.id === active.id);
    const next = tabs[(index + step + tabs.length) % tabs.length];
    select(next.id);
    tabRefs.current.get(next.id)?.focus();
  };

  return (
    <div ref={rootRef} className="flex min-h-0 flex-1 flex-col">
      <SheetHeader className="flex items-center justify-between gap-2 px-4 pb-2">
        <SheetTitle>Settings</SheetTitle>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label="Close settings"
          onClick={onClose}
        >
          <X className="size-5" />
        </Button>
      </SheetHeader>

      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <div
          role="tablist"
          aria-label="Settings sections"
          className="flex shrink-0 gap-2 overflow-x-auto border-b border-border px-4 pb-3 md:w-52 md:flex-col md:gap-1 md:overflow-x-visible md:overflow-y-auto md:border-r md:border-b-0 md:px-3 md:pb-4"
          onKeyDown={onTabKeyDown}
        >
          {tabs.map((tab) => {
            const selected = tab.id === active.id;
            return (
              <button
                key={tab.id}
                ref={(el) => {
                  if (el) tabRefs.current.set(tab.id, el);
                  else tabRefs.current.delete(tab.id);
                }}
                id={tabId(tab.id)}
                type="button"
                role="tab"
                aria-selected={selected}
                aria-controls={panelId}
                tabIndex={selected ? 0 : -1}
                className={cn(
                  "h-9 shrink-0 rounded-full px-4 text-sm font-medium whitespace-nowrap transition-colors focus-visible:ring-2 focus-visible:ring-ring/70 focus-visible:outline-none md:rounded-md md:px-3 md:text-left",
                  selected
                    ? "bg-primary text-primary-foreground"
                    : "bg-secondary text-muted-foreground hover:text-foreground md:bg-transparent md:hover:bg-secondary",
                )}
                onClick={() => select(tab.id)}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        {/* Keyed by tab, so that switching starts at the top and unmounts the previous tab. */}
        <div
          key={active.id}
          id={panelId}
          role="tabpanel"
          aria-labelledby={tabId(active.id)}
          className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pt-3 pb-4 md:px-6"
        >
          <p className="text-xs text-muted-foreground">{active.caption}</p>
          <div className="mt-1 divide-y divide-border/60">
            <ActiveTab id={active.id} {...props} />
          </div>
        </div>
      </div>
    </div>
  );
}

function ActiveTab({
  id,
  theme,
  skipSeconds,
  keepAwake,
  mediaSessionEnabled,
  mediaSessionReady,
  autoplay,
  anilistUsername,
  anilistLoggedIn = false,
  anilistNotice = null,
  onTheme,
  onSkip,
  onKeepAwake,
  onMediaSessionEnabled,
  onAutoplay,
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
          anilistLoggedIn={anilistLoggedIn}
          onTheme={onTheme}
          onSkip={onSkip}
          onKeepAwake={onKeepAwake}
          onMediaSessionEnabled={onMediaSessionEnabled}
        />
      );
    case "room":
      return <RoomTab autoplay={autoplay} onAutoplay={onAutoplay} />;
    case "library":
      return <LibraryTab />;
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
