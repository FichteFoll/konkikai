/**
 * The tabs of the info panel in the now-playing views and the host UI.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */

export type InfoTabId = "up-next" | "series" | "chapters" | "room" | "tracks" | "log";

/**
 * Narrow: the now-playing page of narrow remotes; wide: the left now-playing column;
 * host: below the room panel of the host UI.
 */
export type InfoPanelLayout = "narrow" | "wide" | "host";

export type InfoTab = { id: InfoTabId; label: string };

const LABELS: Record<InfoTabId, string> = {
  "up-next": "Up next",
  series: "Series",
  chapters: "Chapters",
  room: "Room",
  tracks: "Tracks",
  log: "Log",
};

/**
 * The tabs of each layout in display order, the default first.
 * The wide layout has no Up next, since the playlist is next to it;
 * the host has no Room either, since it shows the room above the panel.
 */
const LAYOUT_TABS: Record<InfoPanelLayout, readonly InfoTabId[]> = {
  narrow: ["up-next", "series", "chapters", "room", "tracks", "log"],
  wide: ["series", "chapters", "room", "tracks", "log"],
  host: ["log", "series", "chapters", "tracks"],
};

export function infoTabs(layout: InfoPanelLayout): InfoTab[] {
  return LAYOUT_TABS[layout].map((id) => ({ id, label: LABELS[id] }));
}

export function defaultInfoTab(layout: InfoPanelLayout): InfoTabId {
  return LAYOUT_TABS[layout][0];
}

/** The stored tab when it is among the layout's tabs, else the layout's default. */
export function resolveInfoTab(layout: InfoPanelLayout, stored: string | undefined): InfoTabId {
  return LAYOUT_TABS[layout].find((id) => id === stored) ?? defaultInfoTab(layout);
}
