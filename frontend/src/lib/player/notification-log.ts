/**
 * Client side of the backend's notification log (`GET /api/notifications`).
 *
 * Entries are read with a cursor kept in `localStorage`, shared by every tab
 * of this browser. A visible page shows new entries as toasts and only then
 * advances the cursor; a hidden page raises system notifications and leaves
 * the cursor alone, so a tab discarded in the background still shows them
 * as toasts once the page is opened again.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */

/**
 * `all`: an entry for every browser; `account`: an entry of the AniList account
 * this browser is logged into; `unbound`: an AniList update offered as a login
 * hint to a browser logged into no account.
 */
export type NotificationAudience = "all" | "account" | "unbound";

export type AnilistProgressPayload = {
  kind: "anilist_progress";
  message: string;
  title: string;
  episode: number;
  coverImage: string | null;
  mediaId: number;
  status: string | null;
  completed: boolean;
  needsScore: boolean;
  username: string | null;
};

export type AnilistRewatchPromptPayload = {
  kind: "anilist_rewatch_prompt";
  message: string;
  title: string;
  episode: number;
  coverImage: string | null;
  mediaId: number;
  status: string;
};

type EntryOf<K extends string, P> = {
  seq: number;
  kind: K;
  audience: NotificationAudience;
  /** Seconds since the epoch. */
  created: number;
  payload: P;
};

export type NotificationEntry =
  | EntryOf<"download_failed", { name: string; path: string; error: string }>
  | EntryOf<"download_resumed", { name: string; path: string }>
  | EntryOf<"playlist_rejected", { room: string; message: string }>
  | EntryOf<"anilist_progress", AnilistProgressPayload>
  | EntryOf<"anilist_rewatch_prompt", AnilistRewatchPromptPayload>;

export type NotificationLogPage = {
  ok?: boolean;
  /** The newest sequence number issued, also when its entry is not for this browser. */
  seq: number;
  entries: NotificationEntry[];
};

export type DeliveryPlan = {
  toasts: NotificationEntry[];
  systemNotifications: NotificationEntry[];
  /** The cursor to store; `undefined` leaves the stored one as it is. */
  nextCursor: number | undefined;
};

type StorageLike = Pick<Storage, "getItem" | "setItem">;

const CURSOR_KEY = "konkikai-notification-seq";
const LOGIN_HINT_OFF_KEY = "konkikai-anilist-login-hint-off";

function readItem(storage: StorageLike | undefined, key: string): string | null {
  try {
    return storage?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

function writeItem(storage: StorageLike | undefined, key: string, value: string): void {
  try {
    storage?.setItem(key, value);
  } catch {
    // Private browsing or blocked site data: the caller keeps its own copy.
  }
}

export function readCursor(storage: StorageLike | undefined): number | undefined {
  const raw = readItem(storage, CURSOR_KEY);
  if (raw === null || !/^\d+$/.test(raw)) return undefined;
  const seq = Number(raw);
  return Number.isSafeInteger(seq) ? seq : undefined;
}

export function writeCursor(storage: StorageLike | undefined, seq: number): void {
  writeItem(storage, CURSOR_KEY, String(seq));
}

export function readLoginHintOff(storage: StorageLike | undefined): boolean {
  return readItem(storage, LOGIN_HINT_OFF_KEY) === "1";
}

export function writeLoginHintOff(storage: StorageLike | undefined): void {
  writeItem(storage, LOGIN_HINT_OFF_KEY, "1");
}

/**
 * What to show for a page of the log.
 *
 * `storedCursor` is the cursor re-read from storage right before planning:
 * entries at or before it were already shown by another tab of this browser.
 * Entries arriving while visible become toasts only; while hidden, they raise
 * a system notification once each (tracked by the caller in `notified`) and
 * stay unconsumed, so they are shown as toasts once the page is visible.
 */
export function planDelivery(
  page: NotificationLogPage,
  opts: {
    visible: boolean;
    notified: ReadonlySet<number>;
    loginHintOff: boolean;
    storedCursor: number | undefined;
  },
): DeliveryPlan {
  const { storedCursor } = opts;
  const pending = page.entries.filter(
    (entry) =>
      (storedCursor === undefined || entry.seq > storedCursor) &&
      !(opts.loginHintOff && entry.audience === "unbound"),
  );

  if (!opts.visible) {
    return {
      toasts: [],
      systemNotifications: pending.filter(
        (entry) => entry.kind !== "download_resumed" && !opts.notified.has(entry.seq),
      ),
      nextCursor: undefined,
    };
  }

  return {
    toasts: pending,
    systemNotifications: [],
    nextCursor: Math.max(page.seq, storedCursor ?? 0),
  };
}
