import { useEffect, useState } from "react";
import { toast } from "sonner";
import { konkikaiApi } from "@/lib/player/api";
import { openExternalSync } from "@/lib/player/open-external";

/**
 * konkikai's public AniList OAuth client, registered with https://anilist.co/api/v2/oauth/pin
 * as its redirect URL. response_type=token leads to that pin page with the access token
 * to copy (no client secret, no per-user config). A redirect back to konkikai is not
 * possible: a client has one redirect URL, and every installation has its own origin.
 */
const ANILIST_AUTHORIZE_URL =
  "https://anilist.co/api/v2/oauth/authorize?client_id=60866&response_type=token";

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
    // Permission denied or insecure context; the user can paste manually.
    return null;
  }
}

export type AnilistAuthChange = { loggedIn: boolean; username?: string };

/**
 * This browser's AniList login flow: open the AniList pin page,
 * take the access token from the clipboard or a paste, and log out.
 */
export function useAnilistLogin({
  loggedIn,
  onAuthChange,
}: {
  loggedIn: boolean;
  onAuthChange?: (state: AnilistAuthChange) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [pinMode, setPinMode] = useState(false);
  const [tokenPaste, setTokenPaste] = useState("");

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
    // Host app-mode (can_open_url + standalone) delegates to the backend and
    // returns undefined; otherwise window.open runs on the gesture stack.
    setPinMode(true);
    setTokenPaste("");
    const w = openExternalSync(ANILIST_AUTHORIZE_URL);
    if (w === null) {
      toast.error(
        `Pop-up blocked. Allow pop-ups or open ${ANILIST_AUTHORIZE_URL}`,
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
      const res = await konkikaiApi.anilistLoginWithToken(token);
      if (!res.ok) {
        toast.error(res.error || "Login failed");
        return;
      }
      setPinMode(false);
      setTokenPaste("");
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
      await konkikaiApi.anilistLogout();
    } catch {
      /* ignore */
    } finally {
      setBusy(false);
      onAuthChange?.({ loggedIn: false });
      setPinMode(false);
      if (!quiet) toast("AniList: logged out");
    }
  };

  return {
    busy,
    setBusy,
    /** Whether the token field is shown, after the AniList page was opened. */
    pinMode: pinMode && !loggedIn,
    tokenPaste,
    setTokenPaste,
    startLogin,
    submitToken,
    logout,
  };
}
