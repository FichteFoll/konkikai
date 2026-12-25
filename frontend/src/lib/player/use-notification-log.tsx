import { useEffect, useRef } from "react";
import { toast } from "sonner";
import { konkikaiApi } from "@/lib/player/api";
import { streamHasTopic, subscribeTopic } from "@/lib/player/event-stream";
import {
  planDelivery,
  readCursor,
  readLoginHintOff,
  writeCursor,
  writeLoginHintOff,
  type AnilistProgressPayload,
  type AnilistRewatchPromptPayload,
  type NotificationEntry,
} from "@/lib/player/notification-log";
import { showSystemNotification } from "@/lib/player/system-notifications";
import {
  anilistNotificationBody,
  showAnilistToast,
  type AnilistToastPayload,
} from "@/lib/player/use-anilist-sync";

const CURSOR_KEY = "konkikai-notification-seq";
const POLL_MS = 15_000;
const LOGIN_HINT_MS = 15_000;

function localStorageOrUndefined(): Storage | undefined {
  try {
    return window.localStorage;
  } catch {
    return undefined;
  }
}

function anilistToastPayload(
  payload: AnilistProgressPayload | AnilistRewatchPromptPayload,
): AnilistToastPayload {
  return { ...payload, status: payload.status ?? undefined };
}

/** The hint's subject; the backend may not know the account name. */
function hintSubject(payload: AnilistProgressPayload): string {
  return payload.username ?? "AniList";
}

function loginHintBody(payload: AnilistProgressPayload): string {
  const progress = payload.username
    ? `${payload.username} → ep ${payload.episode}`
    : `Ep ${payload.episode} was watched`;
  return `${progress}. Log in to track your own progress.`;
}

function showLoginHint(payload: AnilistProgressPayload, onLogIn: () => void) {
  const text = payload.message.replace(/^AniList: /, "");
  toast(`${hintSubject(payload)}: ${text}`, {
    duration: LOGIN_HINT_MS,
    description: "Log in to AniList to track your own progress",
    action: { label: "Log in", onClick: onLogIn },
    cancel: {
      label: "Don't suggest again",
      onClick: () => writeLoginHintOff(localStorageOrUndefined()),
    },
  });
}

function showToast(entry: NotificationEntry, onLogIn: () => void) {
  switch (entry.kind) {
    case "download_failed":
      toast.error(`Download failed: ${entry.payload.name}`, {
        description: entry.payload.error,
      });
      return;
    case "download_resumed":
      toast(`Resuming download of ${entry.payload.name}`);
      return;
    case "playlist_rejected":
      toast.error(entry.payload.message);
      return;
    case "anilist_progress":
      if (entry.audience === "unbound") {
        showLoginHint(entry.payload, onLogIn);
        return;
      }
      showAnilistToast(anilistToastPayload(entry.payload));
      return;
    case "anilist_rewatch_prompt":
      showAnilistToast(anilistToastPayload(entry.payload));
      return;
  }
}

function systemNotificationOf(
  entry: NotificationEntry,
): { title: string; body: string; icon?: string; tag: string } | undefined {
  switch (entry.kind) {
    case "download_failed":
      return {
        title: "Download failed",
        body: `${entry.payload.name}: ${entry.payload.error}`,
        tag: `download-${entry.payload.path}`,
      };
    case "download_resumed":
      return undefined;
    case "playlist_rejected":
      return {
        title: "Playlist change rejected",
        body: entry.payload.message,
        tag: `playlist-rejected-${entry.payload.room}`,
      };
    case "anilist_progress":
      if (entry.audience === "unbound") {
        return {
          title: entry.payload.title,
          body: loginHintBody(entry.payload),
          icon: entry.payload.coverImage ?? undefined,
          tag: `anilist-${entry.payload.mediaId}`,
        };
      }
      return anilistSystemNotification(entry.payload);
    case "anilist_rewatch_prompt":
      return anilistSystemNotification(entry.payload);
  }
}

function anilistSystemNotification(payload: AnilistProgressPayload | AnilistRewatchPromptPayload) {
  return {
    title: payload.title || "AniList",
    body: anilistNotificationBody(anilistToastPayload(payload)),
    icon: payload.coverImage ?? undefined,
    tag: `anilist-${payload.mediaId}`,
  };
}

function raiseSystemNotification(entry: NotificationEntry) {
  const notification = systemNotificationOf(entry);
  if (!notification) return;
  const { title, ...options } = notification;
  void showSystemNotification(title, options).catch((err) =>
    console.debug("[notifications] system notification failed", err),
  );
}

/**
 * Shows the backend's notification log: toasts while the page is visible,
 * system notifications while it is hidden (see `planDelivery`).
 * `onLogIn` opens the AniList login, offered by hints to browsers logged into no account.
 */
export function useNotificationLog({ onLogIn }: { onLogIn: () => void }) {
  const onLogInRef = useRef(onLogIn);
  /** Fallback for a browser whose `localStorage` throws, and the newest cursor seen. */
  const cursorRef = useRef<number | undefined>(undefined);
  /** Entries this tab already raised a system notification for. */
  const notifiedRef = useRef(new Set<number>());

  useEffect(() => {
    onLogInRef.current = onLogIn;
  }, [onLogIn]);

  useEffect(() => {
    let cancelled = false;
    let inFlight = false;
    let fetchAgain = false;

    const knownCursor = () => {
      const stored = readCursor(localStorageOrUndefined());
      const current = cursorRef.current;
      if (stored !== undefined && (current === undefined || stored > current)) {
        cursorRef.current = stored;
      }
      return cursorRef.current;
    };

    // Re-read before writing: another tab may have advanced the cursor meanwhile.
    const storeCursor = (seq: number) => {
      const next = Math.max(seq, knownCursor() ?? 0);
      cursorRef.current = next;
      writeCursor(localStorageOrUndefined(), next);
    };

    const fetchOnce = async () => {
      const cursor = knownCursor();
      // Without a cursor, a page fetched with `after` would replay the whole log,
      // so the first fetch only sets the baseline.
      if (cursor === undefined) {
        const page = await konkikaiApi.notifications();
        if (!cancelled) storeCursor(page.seq);
        return;
      }
      const page = await konkikaiApi.notifications(cursor);
      if (cancelled) return;
      const storage = localStorageOrUndefined();
      const plan = planDelivery(page, {
        visible: document.visibilityState === "visible",
        notified: notifiedRef.current,
        loginHintOff: readLoginHintOff(storage),
        storedCursor: knownCursor() ?? cursor,
      });
      for (const entry of plan.toasts) showToast(entry, () => onLogInRef.current());
      for (const entry of plan.systemNotifications) {
        notifiedRef.current.add(entry.seq);
        raiseSystemNotification(entry);
      }
      if (plan.nextCursor !== undefined) storeCursor(plan.nextCursor);
    };

    const refresh = () => {
      if (inFlight) {
        fetchAgain = true;
        return;
      }
      inFlight = true;
      fetchOnce()
        .catch((err) => console.debug("[notifications] fetch failed", err))
        .finally(() => {
          inFlight = false;
          if (cancelled || !fetchAgain) return;
          fetchAgain = false;
          refresh();
        });
    };

    const onTopic = (data: unknown) => {
      const seq = (data as { seq?: unknown } | undefined)?.seq;
      if (typeof seq !== "number") return;
      const cursor = knownCursor();
      if (cursor === undefined || seq > cursor) refresh();
    };
    const onVisibility = () => {
      if (document.visibilityState === "visible") refresh();
    };
    const onStorage = (event: StorageEvent) => {
      if (event.key === CURSOR_KEY) knownCursor();
    };
    // Unlike `backend-sync.ts`, keep polling while hidden: the event stream is
    // closed then, and this poll is a hidden tab's only way to raise system notifications.
    const poll = () => {
      if (document.visibilityState === "hidden" || !streamHasTopic("notifications")) refresh();
    };

    refresh();
    const unsubscribeTopic = subscribeTopic("notifications", onTopic);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("focus", refresh);
    window.addEventListener("storage", onStorage);
    const interval = window.setInterval(poll, POLL_MS);
    return () => {
      cancelled = true;
      unsubscribeTopic();
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("storage", onStorage);
      window.clearInterval(interval);
    };
  }, []);
}
