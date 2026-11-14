import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  planDelivery,
  readCursor,
  readLoginHintOff,
  writeCursor,
  writeLoginHintOff,
  type NotificationEntry,
  type NotificationLogPage,
} from "./notification-log.ts";

function memoryStorage(initial: Record<string, string> = {}) {
  const items = new Map(Object.entries(initial));
  return {
    items,
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => {
      items.set(key, value);
    },
  };
}

const throwingStorage = {
  getItem: (): string | null => {
    throw new Error("SecurityError");
  },
  setItem: (): void => {
    throw new Error("QuotaExceededError");
  },
};

const failed: NotificationEntry = {
  seq: 10,
  kind: "download_failed",
  audience: "all",
  created: 1,
  payload: { name: "a.mkv", path: "/remote/a.mkv", error: "Connection refused" },
};

const resumed: NotificationEntry = {
  seq: 11,
  kind: "download_resumed",
  audience: "all",
  created: 2,
  payload: { name: "b.mkv", path: "/remote/b.mkv" },
};

const progressPayload = {
  kind: "anilist_progress" as const,
  message: "AniList: Show → ep 3",
  title: "Show",
  episode: 3,
  coverImage: null,
  mediaId: 42,
  status: "CURRENT",
  completed: false,
  needsScore: false,
  username: "someone",
};

const progress: NotificationEntry = {
  seq: 12,
  kind: "anilist_progress",
  audience: "account",
  created: 3,
  payload: progressPayload,
};

const hint: NotificationEntry = {
  seq: 13,
  kind: "anilist_progress",
  audience: "unbound",
  created: 4,
  payload: progressPayload,
};

function page(entries: NotificationEntry[], seq = 20): NotificationLogPage {
  return { ok: true, seq, entries };
}

const seqs = (entries: NotificationEntry[]) => entries.map((e) => e.seq);

describe("cursor storage", () => {
  it("reads back a written cursor", () => {
    const storage = memoryStorage();
    writeCursor(storage, 1763112345678);
    assert.equal(storage.items.get("konkikai-notification-seq"), "1763112345678");
    assert.equal(readCursor(storage), 1763112345678);
  });

  it("has no cursor when nothing or garbage is stored", () => {
    assert.equal(readCursor(memoryStorage()), undefined);
    assert.equal(readCursor(memoryStorage({ "konkikai-notification-seq": "abc" })), undefined);
    assert.equal(readCursor(memoryStorage({ "konkikai-notification-seq": "-5" })), undefined);
    assert.equal(readCursor(memoryStorage({ "konkikai-notification-seq": "1.5" })), undefined);
  });

  it("tolerates a missing or throwing storage", () => {
    assert.equal(readCursor(undefined), undefined);
    assert.equal(readCursor(throwingStorage), undefined);
    assert.doesNotThrow(() => writeCursor(undefined, 1));
    assert.doesNotThrow(() => writeCursor(throwingStorage, 1));
  });
});

describe("login hint storage", () => {
  it("is on until it is turned off", () => {
    const storage = memoryStorage();
    assert.equal(readLoginHintOff(storage), false);
    writeLoginHintOff(storage);
    assert.equal(storage.items.get("konkikai-anilist-login-hint-off"), "1");
    assert.equal(readLoginHintOff(storage), true);
  });

  it("tolerates a missing or throwing storage", () => {
    assert.equal(readLoginHintOff(undefined), false);
    assert.equal(readLoginHintOff(throwingStorage), false);
    assert.doesNotThrow(() => writeLoginHintOff(undefined));
    assert.doesNotThrow(() => writeLoginHintOff(throwingStorage));
  });
});

describe("planDelivery", () => {
  const visible = { visible: true, notified: new Set<number>(), loginHintOff: false };
  const hidden = { visible: false, notified: new Set<number>(), loginHintOff: false };

  it("shows every entry as a toast while visible and advances to the page's seq", () => {
    const plan = planDelivery(page([failed, resumed, progress, hint]), {
      ...visible,
      storedCursor: 5,
    });
    assert.deepEqual(seqs(plan.toasts), [10, 11, 12, 13]);
    assert.deepEqual(plan.systemNotifications, []);
    assert.equal(plan.nextCursor, 20);
  });

  it("advances the cursor while visible also when no entry is for this browser", () => {
    const plan = planDelivery(page([], 30), { ...visible, storedCursor: 5 });
    assert.deepEqual(plan.toasts, []);
    assert.equal(plan.nextCursor, 30);
  });

  it("drops entries another tab already showed", () => {
    const plan = planDelivery(page([failed, resumed, progress]), {
      ...visible,
      storedCursor: 11,
    });
    assert.deepEqual(seqs(plan.toasts), [12]);
  });

  it("never moves the cursor back behind another tab's", () => {
    const plan = planDelivery(page([failed], 10), { ...visible, storedCursor: 25 });
    assert.deepEqual(plan.toasts, []);
    assert.equal(plan.nextCursor, 25);
  });

  it("keeps every entry without a stored cursor", () => {
    const plan = planDelivery(page([failed]), { ...visible, storedCursor: undefined });
    assert.deepEqual(seqs(plan.toasts), [10]);
    assert.equal(plan.nextCursor, 20);
  });

  it("drops login hints once they are turned off", () => {
    const plan = planDelivery(page([failed, progress, hint]), {
      ...visible,
      loginHintOff: true,
      storedCursor: 5,
    });
    assert.deepEqual(seqs(plan.toasts), [10, 12]);
    const hiddenPlan = planDelivery(page([hint]), {
      ...hidden,
      loginHintOff: true,
      storedCursor: 5,
    });
    assert.deepEqual(hiddenPlan.systemNotifications, []);
  });

  it("raises system notifications instead of toasts while hidden and keeps the cursor", () => {
    const plan = planDelivery(page([failed, resumed, progress, hint]), {
      ...hidden,
      storedCursor: 5,
    });
    assert.deepEqual(plan.toasts, []);
    assert.deepEqual(seqs(plan.systemNotifications), [10, 12, 13]);
    assert.equal(plan.nextCursor, undefined);
  });

  it("raises each system notification once", () => {
    const plan = planDelivery(page([failed, progress, hint]), {
      ...hidden,
      notified: new Set([10, 13]),
      storedCursor: 5,
    });
    assert.deepEqual(seqs(plan.systemNotifications), [12]);
  });

  it("shows entries already raised as system notifications as toasts once visible", () => {
    const plan = planDelivery(page([failed, progress]), {
      ...visible,
      notified: new Set([10, 12]),
      storedCursor: 5,
    });
    assert.deepEqual(seqs(plan.toasts), [10, 12]);
    assert.deepEqual(plan.systemNotifications, []);
  });

  it("drops entries another tab already showed while hidden", () => {
    const plan = planDelivery(page([failed, progress]), { ...hidden, storedCursor: 10 });
    assert.deepEqual(seqs(plan.systemNotifications), [12]);
  });
});
