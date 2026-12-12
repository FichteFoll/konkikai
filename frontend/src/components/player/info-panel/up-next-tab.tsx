import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";

/** The playlist items that follow the current one until playback stops. */
export function UpNextTab(_props: { anilistInfo: Record<string, AnilistRowInfo> }) {
  return <p className="p-3 text-sm text-muted-foreground">Nothing up next</p>;
}
