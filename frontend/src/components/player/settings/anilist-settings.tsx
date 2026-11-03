import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { AnilistColorLegend } from "@/components/player/settings/anilist-color-legend";
import { AnilistProgressSettings } from "@/components/player/settings/anilist-progress-settings";
import { SettingsSection, ToggleSetting } from "@/components/player/settings/setting-controls";
import { describeNoticeReason } from "@/lib/player/anilist-hold";
import { playerctlApi, type AnilistNotice } from "@/lib/player/api";
import {
  disableNotifications,
  enableNotifications,
  notificationsEnabled,
  notificationsSupported,
} from "@/lib/player/system-notifications";

/**
 * Same public OAuth client Trackma uses. response_type=token → AniList pin page
 * with #access_token=… in the URL (no client secret, no per-user config).
 * https://github.com/z411/trackma/blob/master/trackma/utils.py
 */
const ANILIST_AUTHORIZE_URL =
  "https://anilist.co/api/v2/oauth/authorize?client_id=537&response_type=token";

/** Accept a bare JWT access token (AniList tokens start with eyJ). */
function extractAccessToken(raw: string): string | null {
  const s = raw.trim();
  if (!s) return null;
  const token = (s.split(/[\s&]+/)[0] ?? s).trim();
  if (token.startsWith("eyJ") && token.length >= 20) return token;
  // Fallback: long opaque token without eyJ prefix
  if (/^[A-Za-z0-9._\-|]+$/.test(token) && token.length >= 40) return token;
  return null;
}

/** A JWT access token from the clipboard, if it holds one. */
async function readClipboardToken(): Promise<string | null> {
  if (!navigator.clipboard?.readText) return null;
  try {
    const text = (await navigator.clipboard.readText()).trim();
    // AniList access tokens are JWTs (header starts with eyJ). Ignore URLs / other junk.
    if (!text.startsWith("eyJ")) return null;
    // Take the first whitespace-delimited token in case the user copied extra text
    const token = text.split(/[\s&]+/)[0] ?? text;
    return token.length < 20 ? null : token;
  } catch {
    /* permission denied or insecure context — user can paste manually */
    return null;
  }
}

export function AnilistSettings({
  username,
  loggedIn,
  notice,
  onUsername,
  onAuthChange,
}: {
  username: string;
  loggedIn: boolean;
  /** Why this browser's AniList login was dropped by the server. */
  notice: AnilistNotice | null;
  onUsername: (value: string) => void;
  /** Notify parent when this device's AniList session changes. */
  onAuthChange?: (state: { loggedIn: boolean; username?: string }) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [pinMode, setPinMode] = useState(false);
  const [tokenPaste, setTokenPaste] = useState("");
  const [notify, setNotify] = useState(notificationsEnabled);

  // When returning from the AniList tab, pull a JWT token from the clipboard into the field.
  useEffect(() => {
    if (!pinMode || loggedIn) return;
    const pull = () => {
      void readClipboardToken().then((token) => {
        if (token) setTokenPaste(token);
      });
    };
    const onVis = () => {
      if (document.visibilityState === "visible") pull();
    };
    window.addEventListener("focus", pull);
    document.addEventListener("visibilitychange", onVis);
    // Also try once when pin mode opens (user may already have a token)
    pull();
    return () => {
      window.removeEventListener("focus", pull);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [pinMode, loggedIn]);

  const startLogin = () => {
    // Open immediately on the click gesture so mobile/desktop popup blockers allow it.
    const w = window.open(ANILIST_AUTHORIZE_URL, "_blank", "noopener,noreferrer");
    setPinMode(true);
    setTokenPaste("");
    if (!w) {
      toast.error(
        "Pop-up blocked — allow pop-ups or open anilist.co/api/v2/oauth/authorize?client_id=537&response_type=token",
      );
    } else {
      toast("Log in on AniList, copy the access token, then return here");
    }
  };

  const submitToken = async () => {
    const token = extractAccessToken(tokenPaste);
    if (!token) {
      toast.error("Need an AniList access token (starts with eyJ)");
      return;
    }
    setBusy(true);
    try {
      const res = await playerctlApi.anilistLoginWithToken(token);
      if (!res.ok) {
        toast.error(res.error || "Login failed");
        return;
      }
      setPinMode(false);
      setTokenPaste("");
      if (res.username) onUsername(res.username);
      onAuthChange?.({ loggedIn: true, username: res.username });
      toast.success(res.username ? `AniList: logged in as ${res.username}` : "AniList: logged in");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Login failed");
    } finally {
      setBusy(false);
    }
  };

  /** Also clears a notice on the server, which is all a dismissal needs. */
  const logout = async ({ quiet = false } = {}) => {
    setBusy(true);
    try {
      await playerctlApi.anilistLogout();
    } catch {
      /* ignore */
    } finally {
      setBusy(false);
      onAuthChange?.({ loggedIn: false });
      setPinMode(false);
      if (!quiet) toast("AniList: logged out");
    }
  };

  const flushCache = async () => {
    setBusy(true);
    try {
      const res = await playerctlApi.anilistCacheFlush();
      if (!res.ok) {
        toast.error(res.error || "Could not flush cache");
        return;
      }
      window.dispatchEvent(new Event("pctl-anilist-cache-flushed"));
      toast.success(
        `AniList lists reloaded` +
          (typeof res.ingestedEntries === "number" ? ` (${res.ingestedEntries} entries)` : "") +
          " — refreshing colors",
      );
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not flush cache");
    } finally {
      setBusy(false);
    }
  };

  const toggleNotify = (on: boolean) => {
    if (!on) {
      disableNotifications();
      setNotify(false);
      return;
    }
    void enableNotifications().then((ok) => {
      setNotify(ok);
      if (!ok) toast.error("Notifications are blocked for this site");
    });
  };

  return (
    <SettingsSection title="AniList">
      {notice && !loggedIn ? (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/60 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          <p className="min-w-0 flex-1">
            Your AniList login {describeNoticeReason(notice.reason)}. Log in again.
          </p>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="shrink-0"
            disabled={busy}
            onClick={() => void logout({ quiet: true })}
          >
            Dismiss
          </Button>
        </div>
      ) : null}
      <div className="flex gap-2">
        <Input
          value={username}
          onChange={(e) => onUsername(e.target.value.trimStart())}
          onBlur={(e) => onUsername(e.target.value.trim())}
          placeholder="AniList username"
          autoComplete="username"
          autoCapitalize="off"
          spellCheck={false}
          className="min-w-0 flex-1 font-mono text-sm"
        />
        <Button
          type="button"
          variant="secondary"
          size="sm"
          className="shrink-0"
          disabled={busy}
          onClick={() => (loggedIn ? void logout() : startLogin())}
        >
          {loggedIn ? "Log out" : "Log in"}
        </Button>
      </div>
      {pinMode && !loggedIn ? (
        <div className="flex gap-2">
          <Input
            value={tokenPaste}
            onChange={(e) => setTokenPaste(e.target.value)}
            placeholder="Access token (eyJ…)"
            autoComplete="off"
            className="min-w-0 flex-1 font-mono text-sm"
            onKeyDown={(e) => {
              if (e.key === "Enter") void submitToken();
            }}
          />
          <Button
            type="button"
            size="sm"
            className="shrink-0"
            disabled={busy || !tokenPaste.trim()}
            onClick={() => void submitToken()}
          >
            Confirm
          </Button>
        </div>
      ) : null}

      {loggedIn ? (
        <>
          <ToggleSetting
            title="Notify about updates"
            description={
              notificationsSupported()
                ? "Shows a system notification when a show's progress is updated while this page is in the background."
                : "Requires HTTPS (or localhost) and a browser with notifications."
            }
            checked={notify}
            disabled={!notificationsSupported()}
            onChange={toggleNotify}
          />
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="w-full"
            disabled={busy}
            onClick={() => void flushCache()}
          >
            Flush list cache
          </Button>
        </>
      ) : null}
      <AnilistProgressSettings />
      {loggedIn ? <AnilistColorLegend /> : null}
    </SettingsSection>
  );
}
