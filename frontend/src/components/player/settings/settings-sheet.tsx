import { useState } from "react";
import { ChevronLeft, ChevronRight, Volume2 } from "lucide-react";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { AudioSettingsPanel } from "@/components/player/audio-settings";
import { AnilistSettings } from "@/components/player/settings/anilist-settings";
import { PowerSettings } from "@/components/player/settings/power-settings";
import { SettingsSection } from "@/components/player/settings/setting-controls";
import { SyncplaySettings } from "@/components/player/settings/syncplay-settings";
import { UsageHelp } from "@/components/player/settings/usage-help";
import type { AnilistNotice } from "@/lib/player/api";
import type { SkipSeconds, ThemePreference } from "@/lib/player/types";

type SettingsSheetProps = {
  onOpenChange: (open: boolean) => void;
  theme: ThemePreference;
  skipSeconds: SkipSeconds;
  keepAwake: boolean;
  mediaSessionEnabled: boolean;
  mediaSessionReady: boolean;
  /** Shared server setting — Syncplay room autoplay. */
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
};

export function SettingsSheet({ open, ...props }: SettingsSheetProps & { open: boolean }) {
  return (
    <Sheet open={open} onOpenChange={props.onOpenChange}>
      <SheetContent
        side="bottom"
        className="mx-auto max-h-[85dvh] max-w-6xl overflow-y-auto pb-8 min-[72rem]:border-x"
      >
        {/* Mounted only while open, so every open loads the server settings afresh. */}
        <SettingsPages {...props} />
      </SheetContent>
    </Sheet>
  );
}

function SettingsPages({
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
}: SettingsSheetProps) {
  const [page, setPage] = useState<"main" | "audio">("main");

  return (
    <>
      {page === "audio" ? (
        <>
          <SheetHeader>
            <div className="flex items-center gap-1">
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-8 shrink-0"
                aria-label="Back to settings"
                onClick={() => setPage("main")}
              >
                <ChevronLeft className="size-5" />
              </Button>
              <div className="min-w-0">
                <SheetTitle>Audio Settings</SheetTitle>
              </div>
            </div>
          </SheetHeader>
          <div className="mt-6">
            <AudioSettingsPanel active />
          </div>
        </>
      ) : null}

      {/* Hidden rather than unmounted, so that unsaved drafts survive a visit to the audio page. */}
      <div hidden={page !== "main"}>
        <SheetHeader>
          <SheetTitle>Settings</SheetTitle>
        </SheetHeader>

        <SettingsSection title="Appearance">
          <div className="flex flex-wrap gap-2">
            {(["system", "light", "dark"] as ThemePreference[]).map((t) => (
              <Button
                key={t}
                type="button"
                size="sm"
                variant={theme === t ? "default" : "secondary"}
                onClick={() => onTheme(t)}
                className="capitalize"
              >
                {t}
              </Button>
            ))}
          </div>
        </SettingsSection>

        <SettingsSection title="Skip amount">
          <div className="flex flex-wrap gap-2">
            {([5, 10, 30] as SkipSeconds[]).map((s) => (
              <Button
                key={s}
                type="button"
                size="sm"
                variant={skipSeconds === s ? "default" : "secondary"}
                onClick={() => onSkip(s)}
              >
                {s}s
              </Button>
            ))}
          </div>
        </SettingsSection>

        <SyncplaySettings autoplay={autoplay} onAutoplay={onAutoplay} />

        <SettingsSection title="System">
          <button
            type="button"
            onClick={() => setPage("audio")}
            className="flex w-full items-center gap-3 rounded-xl bg-secondary/60 px-3 py-3 text-left hover:bg-secondary"
          >
            <Volume2 className="size-5 shrink-0 text-muted-foreground" />
            <span className="min-w-0 flex-1 text-sm font-medium">Audio Settings</span>
            <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
          </button>
        </SettingsSection>

        <PowerSettings
          keepAwake={keepAwake}
          mediaSessionEnabled={mediaSessionEnabled}
          mediaSessionReady={mediaSessionReady}
          onKeepAwake={onKeepAwake}
          onMediaSessionEnabled={onMediaSessionEnabled}
        />

        <UsageHelp />

        <AnilistSettings
          username={anilistUsername}
          loggedIn={anilistLoggedIn}
          notice={anilistNotice}
          onUsername={onAnilistUsername}
          onAuthChange={onAnilistAuthChange}
        />
      </div>
    </>
  );
}
