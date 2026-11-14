/** Old `localStorage` keys (from before the rename to konkikai) and their new names. */
export const LEGACY_STORAGE_KEYS: Readonly<Record<string, string>> = {
  "playerctl-web-settings-v1": "konkikai-settings-v1",
  "playerctl-theme": "konkikai-theme",
  "pctl-anilist-watching-extras": "konkikai-anilist-watching-extras",
  "pctl-collapsed-sections": "konkikai-collapsed-sections",
  "pctl-notification-seq": "konkikai-notification-seq",
  "pctl-anilist-login-hint-off": "konkikai-anilist-login-hint-off",
  "pctl-browser-id": "konkikai-browser-id",
  "pctl-anilist-notifications": "konkikai-anilist-notifications",
  "pctl-anilist-logged-in": "konkikai-anilist-logged-in",
  "pctl-anilist-username": "konkikai-anilist-username",
};

function migrateKey(
  storage: Pick<Storage, "getItem" | "setItem" | "removeItem">,
  oldKey: string,
  newKey: string,
): void {
  const value = storage.getItem(oldKey);
  if (value === null) return;
  if (storage.getItem(newKey) === null) storage.setItem(newKey, value);
  storage.removeItem(oldKey);
}

export function migrateLegacyStorage(
  storage: Pick<Storage, "getItem" | "setItem" | "removeItem">,
): void {
  for (const [oldKey, newKey] of Object.entries(LEGACY_STORAGE_KEYS)) {
    try {
      migrateKey(storage, oldKey, newKey);
    } catch {
      // Blocked or full storage: keep migrating the remaining keys.
    }
  }
}
