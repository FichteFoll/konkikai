import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Volume2 } from "lucide-react";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { isWakeLockSupported } from "@/lib/player/use-wake-lock";
import type { SkipSeconds, ThemePreference } from "@/lib/player/types";
import { cn } from "@/lib/utils";
import { AudioSettingsPanel } from "@/components/player/audio-settings";

export function SettingsSheet({
  open,
  onOpenChange,
  theme,
  skipSeconds,
  keepAwake,
  mediaSessionEnabled,
  mediaSessionReady,
  autoplay,
  anilistUsername,
  anilistLoggedIn = false,
  anilistAuthConfigured = true,
  onTheme,
  onSkip,
  onKeepAwake,
  onMediaSessionEnabled,
  onAutoplay,
  onAnilistUsername,
  onAnilistLogin,
  onAnilistLogout,
}: {
  open: boolean;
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
  anilistAuthConfigured?: boolean;
  onAnilistUsername: (value: string) => void;
  onAnilistLogin?: () => void;
  onAnilistLogout?: () => void;
}) {
  const wakeOk = isWakeLockSupported();
  const secure =
    typeof window !== "undefined" ? window.isSecureContext : false;
  const [page, setPage] = useState<"main" | "audio">("main");

  useEffect(() => {
    if (!open) setPage("main");
  }, [open]);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="bottom" className="max-h-[85dvh] overflow-y-auto pb-8">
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
              <AudioSettingsPanel active={open && page === "audio"} />
            </div>
          </>
        ) : (
          <>
            <SheetHeader>
              <SheetTitle>Settings</SheetTitle>
            </SheetHeader>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            Appearance
          </p>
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
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            Skip amount
          </p>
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
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            Syncplay
          </p>
          <label className="flex cursor-pointer items-start justify-between gap-4 rounded-xl bg-secondary/60 px-3 py-3">
            <span className="min-w-0">
              <span className="block text-sm font-medium">Autoplay</span>
              <span className="mt-0.5 block text-xs text-muted-foreground">
                Shared server setting. When on, the room can start playback with a
                single real viewer (the server counts as a second ready client).
              </span>
            </span>
            <input
              type="checkbox"
              className="mt-1 size-4 accent-[var(--playing)]"
              checked={autoplay}
              onChange={(e) => onAutoplay(e.target.checked)}
            />
          </label>
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            System
          </p>
          <button
            type="button"
            onClick={() => setPage("audio")}
            className="flex w-full items-center gap-3 rounded-xl bg-secondary/60 px-3 py-3 text-left hover:bg-secondary"
          >
            <Volume2 className="size-5 shrink-0 text-muted-foreground" />
            <span className="min-w-0 flex-1 text-sm font-medium">Audio Settings</span>
            <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
          </button>
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            Power
          </p>

          <label className="flex cursor-pointer items-start justify-between gap-4 rounded-xl bg-secondary/60 px-3 py-3">
            <span className="min-w-0">
              <span className="block text-sm font-medium">Lock-screen media controls</span>
              <span className="mt-0.5 block text-xs text-muted-foreground">
                Plays a near-silent audio loop so the OS shows media keys. Uses a little extra
                battery — turn off when you do not need them.
                {mediaSessionEnabled && mediaSessionReady
                  ? " · Active"
                  : mediaSessionEnabled
                    ? " · Waiting for a tap to start"
                    : ""}
              </span>
            </span>
            <input
              type="checkbox"
              className="mt-1 size-4 accent-[var(--playing)]"
              checked={mediaSessionEnabled}
              onChange={(e) => onMediaSessionEnabled(e.target.checked)}
            />
          </label>

          <label
            className={cn(
              "flex items-start justify-between gap-4 rounded-xl bg-secondary/60 px-3 py-3",
              wakeOk ? "cursor-pointer" : "opacity-70",
            )}
          >
            <span className="min-w-0">
              <span className="block text-sm font-medium">Keep screen awake</span>
              <span className="mt-0.5 block text-xs text-muted-foreground">
                {wakeOk
                  ? "Uses the Screen Wake Lock API while this page is visible."
                  : secure
                    ? "Wake Lock is not available in this browser."
                    : "Requires HTTPS (or localhost). Plain http://LAN-IP is not a secure context — use a cert or open via localhost."}
              </span>
            </span>
            <input
              type="checkbox"
              className="mt-1 size-4 accent-[var(--playing)]"
              checked={keepAwake}
              disabled={!wakeOk}
              onChange={(e) => onKeepAwake(e.target.checked)}
            />
          </label>
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            How to use
          </p>
          <ul className="space-y-2 rounded-xl bg-secondary/60 px-3 py-3 text-sm text-muted-foreground">
            <li>
              <span className="font-medium text-foreground">Drag</span> — hold the grip on the
              left of a row, then move to reorder.
            </li>
            <li>
              <span className="font-medium text-foreground">Long-press the grip</span> — multi-select;
              tap rows to toggle, drag a selected grip to move the block. Header actions become
              Queue/Next, Delete, and Clear (sticky while you scroll).
            </li>
            <li>
              <span className="font-medium text-foreground">Swipe left</span> on a row — play next
              if it is already above a separator line; otherwise queue it just above the separator.
            </li>
            <li>
              <span className="font-medium text-foreground">Swipe right</span> — select or deselect
              that row.
            </li>
            <li>
              <span className="font-medium text-foreground">Double-tap a title</span> — play that
              item now.
            </li>
            <li>
              <span className="font-medium text-foreground">Long-press a title</span> — copy the
              parsed name; in multi-select, selects the range from the last selected row through
              this one (inclusive).
            </li>
            <li>
              <span className="font-medium text-foreground">⋯ menu</span> — edit the original
              Syncplay line or remove the row.
            </li>
            <li>
              <span className="font-medium text-foreground">Transport</span> — next/prev skip
              chapters when present; long-press next/prev jumps to the next/previous playlist
              item. Skip buttons use your skip amount.
            </li>
          </ul>
        </section>

        <section className="mt-6 space-y-3">
          <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
            AniList
          </p>
          <div className="flex gap-2">
            <Input
              value={anilistUsername}
              onChange={(e) => onAnilistUsername(e.target.value.trimStart())}
              onBlur={(e) => onAnilistUsername(e.target.value.trim())}
              placeholder="AniList username"
              autoComplete="username"
              autoCapitalize="off"
              spellCheck={false}
              className="min-w-0 flex-1 font-mono text-sm"
            />
            {anilistLoggedIn ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                className="shrink-0"
                onClick={() => onAnilistLogout?.()}
              >
                Log out
              </Button>
            ) : (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                className="shrink-0"
                disabled={!anilistAuthConfigured}
                title={
                  anilistAuthConfigured
                    ? "Authorize PlayerCTL on AniList"
                    : "Server missing ANILIST_CLIENT_ID / SECRET"
                }
                onClick={() => onAnilistLogin?.()}
              >
                Log in
              </Button>
            )}
          </div>
          {anilistLoggedIn ? (
            <p className="text-[10px] text-muted-foreground">
              Logged in — progress updates when you watch ≥2 min (or the full short file).
            </p>
          ) : null}
        </section>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
