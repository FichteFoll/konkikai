import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";

/** Whether the current item has no AniList match to show. */
export function useSeriesIsEmpty(_anilistInfo: Record<string, AnilistRowInfo>): boolean {
  return false;
}
