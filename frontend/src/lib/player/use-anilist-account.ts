import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import {
  describeNoticeReason,
  readHoldMemory,
  shouldAddHold,
  writeHoldMemory,
} from "@/lib/player/anilist-hold";
import {
  anilistReleaseUrl,
  playerctlApi,
  type AnilistNotice,
  type AnilistSyncState,
} from "@/lib/player/api";
import { isStreamOpen, subscribeOpen, subscribeTopic } from "@/lib/player/event-stream";
import {
  ANILIST_USER_KEY,
  readAnilistLoggedIn,
  useAnilistSync,
  writeAnilistLoggedIn,
} from "@/lib/player/use-anilist-sync";

/** Whether the AniList status was loaded; `accountName` is only known once it was. */
export type AnilistAccountStatus = "loading" | "failed" | "loaded";

/** Lets a later status replace or close the toast of a dropped login. */
const NOTICE_TOAST_ID = "anilist-notice";

function readStoredUsername() {
  try {
    return localStorage.getItem(ANILIST_USER_KEY) ?? "";
  } catch {
    return "";
  }
}

/**
 * This browser's AniList login, its sync hold and the lookup username.
 * Follows the server state on reconnects, `anilist` events and when the tab returns.
 */
export function useAnilistAccount({
  isLocal,
  onLogInAgain,
}: {
  isLocal: boolean;
  /** Stable callback for the "Log in" action of a dropped-login notice. */
  onLogInAgain: () => void;
}) {
  const [username, setUsername] = useState(readStoredUsername);
  const [loggedIn, setLoggedIn] = useState(() => readAnilistLoggedIn());
  /** The logged-in account; `username` is also an editable lookup name. */
  const [accountName, setAccountName] = useState("");
  const [accountStatus, setAccountStatus] = useState<AnilistAccountStatus>("loading");
  const [syncState, setSyncState] = useState<AnilistSyncState | null>(null);
  const [watchEnabled, setWatchEnabled] = useState(true);
  const [notice, setNotice] = useState<AnilistNotice | null>(null);
  // Read by the `pagehide` handler, which would otherwise see a stale closure.
  const syncRef = useRef<AnilistSyncState | null>(null);
  /** From `/api/capabilities`; `null` until known, since a host tab must never add holds. */
  const localRef = useRef<boolean | null>(null);
  /** Set from a hold request until the status load that follows it has finished. */
  const holdPendingRef = useRef(false);
  /** A refresh during a pending hold skipped its decision and has to be repeated. */
  const refreshSkippedRef = useRef(false);
  /** Concurrent refreshes may answer out of order; only the latest request applies. */
  const statusRequestRef = useRef(0);
  const shownNoticeRef = useRef<string | null>(null);

  useAnilistSync(loggedIn);

  const rememberUsername = useCallback((name: string) => {
    setUsername(name);
    try {
      localStorage.setItem(ANILIST_USER_KEY, name);
    } catch {
      /* ignore */
    }
  }, []);

  /**
   * Logging out clears the notice on the server, like the dismissal in the settings.
   * The resulting `anilist` event refreshes the status in every tab.
   */
  const dismissNotice = useCallback(() => {
    setNotice(null);
    void playerctlApi.anilistLogout().catch(() => {
      toast.error("Could not dismiss the AniList notice");
    });
  }, []);

  /**
   * Fetch and apply this browser's AniList status;
   * `undefined` when the request failed or a later one was started meanwhile.
   */
  const loadStatus = useCallback(async () => {
    const request = ++statusRequestRef.current;
    setAccountStatus("loading");
    let res: Awaited<ReturnType<typeof playerctlApi.anilistAuthStatus>>;
    try {
      res = await playerctlApi.anilistAuthStatus();
    } catch {
      if (request === statusRequestRef.current) setAccountStatus("failed");
      return undefined;
    }
    if (request !== statusRequestRef.current) return undefined;
    setAccountStatus("loaded");
    const sync = res.loggedIn ? (res.sync ?? null) : null;
    setLoggedIn(res.loggedIn);
    writeAnilistLoggedIn(res.loggedIn);
    setAccountName(res.loggedIn ? (res.username ?? "") : "");
    if (res.loggedIn && res.username) rememberUsername(res.username);
    setSyncState(sync);
    syncRef.current = sync;
    setWatchEnabled(res.watchEnabled ?? true);

    const notice = res.notice ?? null;
    setNotice(notice);
    const noticeKey = notice ? `${notice.reason}:${notice.username}` : null;
    if (noticeKey !== shownNoticeRef.current) {
      shownNoticeRef.current = noticeKey;
      if (notice) {
        toast.error(
          `AniList login for ${notice.username} ${describeNoticeReason(notice.reason)} - log in again`,
          {
            id: NOTICE_TOAST_ID,
            duration: 30_000,
            action: { label: "Log in", onClick: onLogInAgain },
            cancel: { label: "Dismiss", onClick: dismissNotice },
          },
        );
      } else {
        toast.dismiss(NOTICE_TOAST_ID);
      }
    }
    return { loggedIn: res.loggedIn, sync };
  }, [rememberUsername, onLogInAgain, dismissNotice]);

  const resolveLocal = useCallback(async () => {
    if (localRef.current === null) {
      try {
        const caps = await playerctlApi.capabilities();
        if (typeof caps?.local === "boolean") localRef.current = caps.local;
      } catch {
        /* retried on the next refresh */
      }
    }
    return localRef.current;
  }, []);

  /**
   * Refresh the AniList status and, in a remote tab, follow the account state
   * by adding this tab's hold (see `shouldAddHold`).
   */
  const refresh = useCallback(async (): Promise<void> => {
    const memory = readHoldMemory();
    const [status, local] = await Promise.all([loadStatus(), resolveLocal()]);
    if (holdPendingRef.current) {
      refreshSkippedRef.current = true;
      return;
    }
    if (!status) return;
    const { loggedIn, sync } = status;
    // While the locality is unknown, a tab that would hold as a remote tab
    // defers both the hold and the memory write: writing `held: false` now
    // would forget a hold that a reload has to re-add.
    const addHold = shouldAddHold({ local: local ?? false, loggedIn, sync, memory });
    if (!addHold) {
      writeHoldMemory({ held: sync?.heldHere ?? false, offEpoch: sync?.offEpoch ?? 0 });
      return;
    }
    if (local === null) return;
    holdPendingRef.current = true;
    try {
      const res = await playerctlApi.anilistSetSync(true);
      if (res.sync) {
        writeHoldMemory({ held: res.sync.heldHere, offEpoch: res.sync.offEpoch });
      }
      await loadStatus();
    } catch {
      /* the server state is unchanged, so no event retriggers this */
    } finally {
      holdPendingRef.current = false;
    }
    if (refreshSkippedRef.current) {
      refreshSkippedRef.current = false;
      await refresh();
    }
  }, [loadStatus, resolveLocal]);

  useEffect(() => {
    void refresh();
    const onRefresh = () => void refresh();
    const onVisibility = () => {
      if (document.visibilityState === "visible") onRefresh();
    };
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) onRefresh();
    };
    let wasOpen = isStreamOpen();
    const unsubscribeOpen = subscribeOpen((open) => {
      if (open && !wasOpen) onRefresh();
      wasOpen = open;
    });
    const unsubscribeTopic = subscribeTopic("anilist", onRefresh);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pageshow", onPageShow);
    return () => {
      unsubscribeOpen();
      unsubscribeTopic();
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pageshow", onPageShow);
    };
  }, [refresh]);

  // The backend ignores a release from the host UI.
  useEffect(() => {
    if (isLocal) return;
    const onPageHide = () => {
      if (!holdPendingRef.current) {
        const sync = syncRef.current;
        writeHoldMemory({ held: sync?.heldHere ?? false, offEpoch: sync?.offEpoch ?? 0 });
      }
      navigator.sendBeacon(anilistReleaseUrl());
    };
    window.addEventListener("pagehide", onPageHide);
    return () => window.removeEventListener("pagehide", onPageHide);
  }, [isLocal]);

  /** The lookup username as edited in the settings; empty forgets it. */
  const changeUsername = useCallback((name: string) => {
    setUsername(name);
    try {
      if (name) localStorage.setItem(ANILIST_USER_KEY, name);
      else localStorage.removeItem(ANILIST_USER_KEY);
    } catch {
      /* ignore */
    }
  }, []);

  /** Applies a login or logout from the settings, then confirms it with the server. */
  const applyAuthChange = useCallback(
    (state: { loggedIn: boolean; username?: string }) => {
      setLoggedIn(state.loggedIn);
      writeAnilistLoggedIn(state.loggedIn);
      if (state.username) rememberUsername(state.username);
      void refresh();
    },
    [rememberUsername, refresh],
  );

  return {
    username,
    loggedIn,
    accountName,
    accountStatus,
    syncState,
    watchEnabled,
    notice,
    refresh,
    changeUsername,
    applyAuthChange,
  };
}
