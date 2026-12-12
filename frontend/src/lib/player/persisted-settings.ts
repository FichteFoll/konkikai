import type { AddSheetTabId } from "./add-sheet-tabs";
import type { AnilistTitleLanguage } from "./anilist-title-language";
import type { InfoTabId } from "./info-tabs";
import type { SwipeActionId } from "./swipe-actions";
import type { SkipSeconds, ThemePreference } from "./types";

const SETTINGS_KEY = "konkikai-settings-v1";

export type PersistedSettings = {
  skipSeconds?: SkipSeconds;
  theme?: ThemePreference;
  keepAwake?: boolean;
  mediaSessionEnabled?: boolean;
  showRemaining?: boolean;
  swipeLeft?: SwipeActionId;
  swipeRight?: SwipeActionId;
  addSheetTab?: AddSheetTabId;
  anilistTitleLanguage?: AnilistTitleLanguage;
  nowPlayingTab?: InfoTabId;
};

let settingsCache: PersistedSettings | null = null;

export function loadPersistedSettings(): PersistedSettings {
  if (settingsCache) return settingsCache;
  if (typeof window === "undefined") {
    settingsCache = {};
    return settingsCache;
  }
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    settingsCache = raw ? (JSON.parse(raw) as PersistedSettings) : {};
  } catch {
    settingsCache = {};
  }
  return settingsCache;
}

export function persistSettings(patch: PersistedSettings) {
  if (typeof window === "undefined") return;
  try {
    const next = { ...loadPersistedSettings(), ...patch };
    settingsCache = next;
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(next));
  } catch {
    /* private mode / quota */
  }
}
