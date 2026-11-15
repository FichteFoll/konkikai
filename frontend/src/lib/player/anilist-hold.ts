/**
 * Client side of the AniList hold protocol: a remote tab holds its account's
 * progress updates on while it is open.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */
export type HoldMemory = { held: boolean; offEpoch: number };

export type NoticeReason = "expired" | "revoked" | "removed";

const HOLD_MEMORY_KEY = "konkikai-anilist-hold";

export function shouldAddHold({
  local,
  loggedIn,
  sync,
  memory,
}: {
  local: boolean;
  loggedIn: boolean;
  sync: { enabled: boolean; heldHere: boolean; offEpoch: number } | null;
  memory: HoldMemory | null;
}): boolean {
  if (local || !loggedIn || !sync || sync.heldHere) return false;
  // Also covers a reload whose status arrives before the old page's release beacon.
  if (sync.enabled) return true;
  // The release beacon came first, the tab was restored, or the backend restarted.
  // An advanced `offEpoch` means someone switched the account off meanwhile.
  return Boolean(memory?.held) && memory?.offEpoch === sync.offEpoch;
}

export function readHoldMemory(): HoldMemory | null {
  try {
    const raw = sessionStorage.getItem(HOLD_MEMORY_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<HoldMemory>;
    if (typeof parsed.held !== "boolean" || typeof parsed.offEpoch !== "number") {
      return null;
    }
    return { held: parsed.held, offEpoch: parsed.offEpoch };
  } catch {
    return null;
  }
}

export function writeHoldMemory(memory: HoldMemory): void {
  try {
    sessionStorage.setItem(HOLD_MEMORY_KEY, JSON.stringify(memory));
  } catch {
    /* ignore */
  }
}

/** Completes "Your AniList login ..." */
export function describeNoticeReason(reason: NoticeReason): string {
  switch (reason) {
    case "expired":
      return "expired";
    case "revoked":
      return "was revoked";
    case "removed":
      return "was removed by the host";
  }
}
