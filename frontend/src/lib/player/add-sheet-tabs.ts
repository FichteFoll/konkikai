/**
 * The tabs of the add sheet.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */

export type AddSheetTabId = "browse" | "path" | "anilist";

export type AddSheetTab = { id: AddSheetTabId; label: string };

const TABS: readonly AddSheetTab[] = [
  { id: "browse", label: "Browse" },
  { id: "path", label: "Path / URL" },
  { id: "anilist", label: "AniList" },
];

/** The tabs in display order; AniList only while logged in. */
export function addSheetTabs(anilistLoggedIn: boolean): AddSheetTab[] {
  return TABS.filter((tab) => anilistLoggedIn || tab.id !== "anilist");
}

/** The remembered tab when it is among `tabs`, else "browse". */
export function initialAddSheetTab(
  tabs: AddSheetTab[],
  remembered: string | undefined,
): AddSheetTabId {
  return tabs.find((tab) => tab.id === remembered)?.id ?? "browse";
}
