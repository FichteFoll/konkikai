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
import { playerctlApi } from "@/lib/player/api";
import { toast } from "sonner";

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
  onTheme,
  onSkip,
  onKeepAwake,
  onMediaSessionEnabled,
  onAutoplay,
  onAnilistUsername,
  onAnilistAuthChange,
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
  onAnilistUsername: (value: string) => void;
  /** Notify parent when this device's AniList session changes. */
  onAnilistAuthChange?: (state: { loggedIn: boolean; username?: string }) => void;
}) {
  const wakeOk = isWakeLockSupported();
  const [anilistBusy, setAnilistBusy] = useState(false);
  const [anilistPinMode, setAnilistPinMode] = useState(false);
  const [anilistTokenPaste, setAnilistTokenPaste] = useState("");
  /** Client ID only (public) — required to open AniList authorize; no secret for token flow. */
  const OAUTH_CLIENT_KEY = "pctl-anilist-oauth-client";

  const ensureClientId = (): string | null => {
    let id = "";
    try {
      id = localStorage.getItem(OAUTH_CLIENT_KEY) ?? "";
    } catch {
      id = "";
    }
    if (!id) {
      id =
        window
          .prompt(
            "Create a free API client at anilist.co/settings/developer, then paste the Client ID (saved only on this device):",
            "",
          )
          ?.trim() || "";
      if (!id) return null;
      try {
        localStorage.setItem(OAUTH_CLIENT_KEY, id);
      } catch {
        /* ignore */
      }
    }
    return id;
  };

  /** Extract access_token from raw token, full pin URL, or hash fragment. */
  const extractAccessToken = (raw: string): string | null => {
    const s = raw.trim();
    if (!s) return null;
    // Full URL or hash: ...#access_token=...&token_type=Bearer
    const fromHash = s.match(/access_token=([^&\s#]+)/i);
    if (fromHash?.[1]) {
      try {
        return decodeURIComponent(fromHash[1]);
      } catch {
        return fromHash[1];
      }
    }
    // Bare token (long alphanumeric / jwt-like)
    if (/^[A-Za-z0-9._\-|]+$/.test(s) && s.length >= 20) return s;
    return null;
  };

  const startAnilistLogin = async () => {
    const clientId = ensureClientId();
    if (!clientId) return;
    setAnilistBusy(true);
    try {
      const res = await playerctlApi.anilistAuthorizeUrl(clientId);
      if (!res.authorizeUrl) {
        toast.error(res.error || "Could not start AniList login");
        return;
      }
      window.open(res.authorizeUrl, "_blank", "noopener,noreferrer");
      setAnilistPinMode(true);
      setAnilistTokenPaste("");
      toast("Log in on AniList, then copy the token from the pin page URL");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "AniList login failed");
    } finally {
      setAnilistBusy(false);
    }
  };

  const submitAnilistToken = async () => {
    const token = extractAccessToken(anilistTokenPaste);
    if (!token) {
      toast.error("Paste the access_token from the AniList pin page URL");
      return;
    }
    setAnilistBusy(true);
    try {
      const res = await playerctlApi.anilistLoginWithToken(token);
      if (!res.ok) {
        toast.error(res.error || "Login failed");
        return;
      }
      setAnilistPinMode(false);
      setAnilistTokenPaste("");
      if (res.username) onAnilistUsername(res.username);
      onAnilistAuthChange?.({ loggedIn: true, username: res.username });
      toast.success(res.username ? `AniList: logged in as ${res.username}` : "AniList: logged in");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Login failed");
    } finally {
      setAnilistBusy(false);
    }
  };

  const logoutAnilist = async () => {
    setAnilistBusy(true);
    try {
      await playerctlApi.anilistLogout();
    } catch {
      /* ignore */
    } finally {
      setAnilistBusy(false);
      onAnilistAuthChange?.({ loggedIn: false });
      setAnilistPinMode(false);
      toast("AniList: logged out");
    }
  };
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
                disabled={anilistBusy}
                onClick={() => void logoutAnilist()}
              >
                Log out
              </Button>
            ) : (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                className="shrink-0"
                disabled={anilistBusy}
                onClick={() => void startAnilistLogin()}
              >
                Log in
              </Button>
            )}
          </div>
          {anilistPinMode && !anilistLoggedIn ? (
            <div className="flex gap-2">
              <Input
                value={anilistTokenPaste}
                onChange={(e) => setAnilistTokenPaste(e.target.value)}
                placeholder="Paste pin URL or access_token"
                autoComplete="off"
                className="min-w-0 flex-1 font-mono text-sm"
                onKeyDown={(e) => {
                  if (e.key === "Enter") void submitAnilistToken();
                }}
              />
              <Button
                type="button"
                size="sm"
                className="shrink-0"
                disabled={anilistBusy || !anilistTokenPaste.trim()}
                onClick={() => void submitAnilistToken()}
              >
                Confirm
              </Button>
            </div>
          ) : null}
        </section>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
