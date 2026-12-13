/**
 * The tabs of the info panel in the remote now-playing views.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */

export type InfoTabId = "up-next" | "series" | "chapters" | "room" | "tracks";

/** Narrow: the now-playing page of narrow remotes; wide: the left now-playing column. */
export type InfoPanelLayout = "narrow" | "wide";

export type InfoTab = { id: InfoTabId; label: string };

const TABS: readonly InfoTab[] = [
  { id: "up-next", label: "Up next" },
  { id: "series", label: "Series" },
  { id: "chapters", label: "Chapters" },
  { id: "room", label: "Room" },
  { id: "tracks", label: "Tracks" },
];

/** The tabs in display order; the wide layout has no Up next, since the playlist is next to it. */
export function infoTabs(layout: InfoPanelLayout): InfoTab[] {
  return TABS.filter((tab) => layout === "narrow" || tab.id !== "up-next");
}

export function defaultInfoTab(layout: InfoPanelLayout): InfoTabId {
  return layout === "narrow" ? "up-next" : "series";
}

/** The stored tab when it is among the layout's tabs, else the layout's default. */
export function resolveInfoTab(layout: InfoPanelLayout, stored: string | undefined): InfoTabId {
  return infoTabs(layout).find((tab) => tab.id === stored)?.id ?? defaultInfoTab(layout);
}
