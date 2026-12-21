/**
 * The tabs of the settings sheet, grouped by who a setting affects.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */

export type SettingsTabId = "device" | "room" | "library" | "anilist" | "audio";

export type SettingsTab = { id: SettingsTabId; label: string; caption: string };

const TABS: readonly SettingsTab[] = [
  { id: "device", label: "This device", caption: "Only this browser" },
  { id: "room", label: "Room", caption: "Everyone using this konkikai" },
  { id: "library", label: "Library", caption: "The host computer" },
  {
    id: "anilist",
    label: "AniList",
    caption: "Your login is per browser; the progress rule applies to everyone",
  },
  { id: "audio", label: "Audio output", caption: "The host computer" },
];

const HOST_ONLY: readonly SettingsTabId[] = ["room", "library"];

/** The tabs shown to the host UI (`isLocal`) or to a LAN client, in display order. */
export function settingsTabs(isLocal: boolean): SettingsTab[] {
  return TABS.filter((tab) => isLocal || !HOST_ONLY.includes(tab.id));
}
