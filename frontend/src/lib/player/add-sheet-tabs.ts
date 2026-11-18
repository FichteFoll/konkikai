/**
 * The tabs of the add sheet.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */

export type AddSheetTabId = "browse" | "path" | "anilist-progress" | "anilist-search";

export type AddSheetTab = { id: AddSheetTabId; label: string };

const TABS: readonly AddSheetTab[] = [
  { id: "browse", label: "Browse" },
  { id: "path", label: "Path / URL" },
  { id: "anilist-progress", label: "AniList Progress" },
  { id: "anilist-search", label: "AniList Search" },
];

/** The tabs in display order; AniList tabs only while logged in. */
export function addSheetTabs(anilistLoggedIn: boolean): AddSheetTab[] {
  return TABS.filter(
    (tab) => anilistLoggedIn || (tab.id !== "anilist-progress" && tab.id !== "anilist-search"),
  );
}

/** The remembered tab when it is among `tabs`, else "browse". */
export function initialAddSheetTab(
  tabs: AddSheetTab[],
  remembered: string | undefined,
): AddSheetTabId {
  // Migrate the previous single "anilist" id to Progress.
  const key = remembered === "anilist" ? "anilist-progress" : remembered;
  return tabs.find((tab) => tab.id === key)?.id ?? "browse";
}
