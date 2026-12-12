import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";

/** AniList details of the current item's match. */
export function SeriesTab(_props: {
  anilistInfo: Record<string, AnilistRowInfo>;
  anilistLoggedIn: boolean;
}) {
  return <p className="p-3 text-sm text-muted-foreground">No AniList match</p>;
}
