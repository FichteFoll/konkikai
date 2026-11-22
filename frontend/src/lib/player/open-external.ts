import { toast } from "sonner";
import { konkikaiApi } from "@/lib/player/api";

/**
 * True when the SPA is running as a standalone / app-mode window
 * (Chromium/Edge `--app=…`, installed PWA, iOS "Add to Home Screen").
 *
 * `--app` reports `standalone`. Other display modes (fullscreen,
 * window-controls-overlay) are not treated as app mode here.
 */
export function isAppMode(): boolean {
  if (typeof window === "undefined") return false;
  try {
    if (window.matchMedia("(display-mode: standalone)").matches) return true;
    if (window.matchMedia("(display-mode: minimal-ui)").matches) return true;
    // Legacy iOS Safari home-screen web apps
    const nav = window.navigator as Navigator & { standalone?: boolean };
    if (nav.standalone === true) return true;
  } catch {
    /* ignore */
  }
  return false;
}

/** Cached from `/api/capabilities`; null until a successful probe. */
let canOpenUrlCache: boolean | null = null;
let canOpenUrlInflight: Promise<boolean> | null = null;

/**
 * Seed the host-open cache from an already-fetched capabilities payload
 * (e.g. the bootstrap call in `backend-sync`). Avoids a second request and
 * an import-time network side effect.
 */
export function noteCapabilities(caps: {
  can_open_url?: boolean;
  local?: boolean;
} | null | undefined): void {
  if (!caps) return;
  if (typeof caps.can_open_url === "boolean") {
    canOpenUrlCache = caps.can_open_url;
  } else if (typeof caps.local === "boolean") {
    canOpenUrlCache = caps.local;
  }
}

/**
 * Whether this client may ask the host to open URLs in the system browser.
 * Only the loopback host gets `can_open_url: true`; LAN / PWA clients do not,
 * so they must keep the synchronous `window.open` path (user gesture).
 *
 * Failures are not cached: a backend that is still starting must not lock
 * the feature off until a page reload.
 */
export async function resolveCanOpenUrl(): Promise<boolean> {
  if (canOpenUrlCache !== null) return canOpenUrlCache;
  if (canOpenUrlInflight) return canOpenUrlInflight;
  canOpenUrlInflight = (async () => {
    try {
      const caps = await konkikaiApi.capabilities();
      noteCapabilities(caps);
    } catch {
      /* leave null so the next call retries */
    } finally {
      canOpenUrlInflight = null;
    }
    return canOpenUrlCache ?? false;
  })();
  return canOpenUrlInflight;
}

/** Synchronous read of the cache (false until capabilities have succeeded). */
export function canOpenUrlCached(): boolean {
  return canOpenUrlCache === true;
}

function openBlank(href: string): Window | null {
  // Do not pass "noopener"/"noreferrer" as window features: per HTML those
  // make window.open return null even when the tab opens, which we need for
  // popup-blocked detection. Clear opener after a successful open instead.
  // Referer is suppressed via <meta name="referrer" content="no-referrer">.
  const w = window.open(href, "_blank");
  if (w) {
    try {
      w.opener = null;
    } catch {
      /* ignore */
    }
  }
  return w;
}

/**
 * Prefer the host OS browser only when we already know this is the loopback
 * host *and* the window is in app mode. Otherwise use a synchronous
 * `window.open` so popup blockers still see the user gesture.
 *
 * Returns the opened `Window` when `window.open` was used (null if blocked),
 * or `undefined` when the open was delegated to the host or the URL was empty.
 *
 * First click in host app mode before capabilities resolve falls through to
 * window.open (another app window once); that is intentional until the cache
 * is warm.
 */
export function openExternalSync(url: string): Window | null | undefined {
  const href = (url || "").trim();
  if (!href) return undefined;
  if (isAppMode() && canOpenUrlCached()) {
    void openExternal(href);
    return undefined;
  }
  return openBlank(href);
}

/**
 * Open an external http(s) URL.
 *
 * - Host app-mode (`can_open_url` + standalone): POST /api/open_url.
 * - Everything else: `window.open` (no capabilities probe in a normal tab).
 *
 * On a reported host failure (ok:false), toast and do not open another app
 * window. On a network error talking to the backend, fall back to window.open.
 */
export async function openExternal(url: string): Promise<void> {
  const href = (url || "").trim();
  if (!href) return;

  // Normal tabs must not wait on capabilities (gesture + latency).
  if (!isAppMode()) {
    openBlank(href);
    return;
  }
  if (!(await resolveCanOpenUrl())) {
    openBlank(href);
    return;
  }

  try {
    const res = await konkikaiApi.openUrl(href);
    if (res?.ok) return;
    console.debug("[openExternal] host open failed", res?.error);
    toast.error("Couldn't open your browser");
  } catch (e) {
    // Backend unreachable — last resort so the link is not completely dead.
    console.debug("[openExternal] host open error", e);
    openBlank(href);
  }
}
