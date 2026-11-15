/** Per-device opt-in for system notifications of AniList updates and failed downloads. */

const ENABLED_KEY = "konkikai-anilist-notifications";
const SW_URL = "/notification-sw.js";

export function notificationsSupported(): boolean {
  return typeof window !== "undefined" && "Notification" in window && window.isSecureContext;
}

export function notificationsEnabled(): boolean {
  if (!notificationsSupported() || Notification.permission !== "granted") return false;
  try {
    return localStorage.getItem(ENABLED_KEY) === "1";
  } catch {
    return false;
  }
}

function storeEnabled(value: boolean) {
  try {
    if (value) localStorage.setItem(ENABLED_KEY, "1");
    else localStorage.removeItem(ENABLED_KEY);
  } catch {
    /* private mode / quota */
  }
}

export interface EnableNotificationsResult {
  enabled: boolean;
  serviceWorkerError?: string;
}

/**
 * Ask for permission (needs a user gesture); reports whether notifications are now on
 * and why the service worker could not be registered, if it could not.
 */
export async function enableNotifications(): Promise<EnableNotificationsResult> {
  if (!notificationsSupported()) return { enabled: false };
  const permission = await Notification.requestPermission();
  if (permission !== "granted") return { enabled: false };
  storeEnabled(true);
  try {
    await navigator.serviceWorker?.register(SW_URL);
  } catch (error) {
    return {
      enabled: true,
      serviceWorkerError: error instanceof Error ? error.message : String(error),
    };
  }
  return { enabled: true };
}

/** Whether the browser supports service workers but holds none for notifications. */
export async function serviceWorkerMissing(): Promise<boolean> {
  if (!navigator.serviceWorker) return false;
  const registration = await navigator.serviceWorker.getRegistration(SW_URL).catch(() => undefined);
  return !registration;
}

export function disableNotifications() {
  storeEnabled(false);
}

export async function showSystemNotification(
  title: string,
  options: { body?: string; icon?: string; tag?: string },
) {
  if (!notificationsEnabled()) return;
  const registration = await navigator.serviceWorker
    ?.getRegistration(SW_URL)
    .catch(() => undefined);
  if (registration) {
    await registration.showNotification(title, options);
    return;
  }
  try {
    new Notification(title, options);
  } catch {
    /* constructor unavailable (Android) and no service worker registered */
  }
}
