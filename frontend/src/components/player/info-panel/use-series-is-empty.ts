import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import { seriesState } from "@/lib/player/series-details";
import { usePlayerStore } from "@/lib/player/store";

/** Whether the current item has no AniList match to show. */
export function useSeriesIsEmpty(anilistInfo: Record<string, AnilistRowInfo>): boolean {
  const source = usePlayerStore((s) => s.playlist[s.currentIndex]?.source ?? null);
  return seriesState(source, source === null ? undefined : anilistInfo[source]) !== "matched";
}
