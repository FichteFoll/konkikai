import { useMemo } from "react";
import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import { displayTitle } from "@/lib/player/anilist-title-language";
import { anilistEpisodeTone, type AnilistListTone } from "@/lib/player/anilist-tones";
import { nowPlayingHeading } from "@/lib/player/now-playing-lines";
import { getActiveTrack } from "@/lib/player/player-runtime";
import { usePlayerStore } from "@/lib/player/store";
import type { MediaItem } from "@/lib/player/types";

export type NowPlayingHeading = {
  /** The active track, or null when nothing is loaded. */
  track: MediaItem | null;
  /** The series title in the chosen AniList title language, or "No media". */
  title: string;
  episodeLabel?: string;
  /** The kind and episode title, such as "OVA, Arrival", when the file name carries them. */
  subtitle?: string;
  /** The AniList colour of the episode number, or null for the default colour. */
  episodeTone: AnilistListTone;
};

/** The active track's title line, as the playlist shows its current row. */
export function useNowPlayingHeading(
  anilistInfo: Record<string, AnilistRowInfo>,
  anilistLoggedIn: boolean,
): NowPlayingHeading {
  const playback = usePlayerStore((s) => s.playback);
  const playlist = usePlayerStore((s) => s.playlist);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const titleLanguage = usePlayerStore((s) => s.anilistTitleLanguage);
  const track = useMemo(
    () => getActiveTrack({ playlist, currentIndex, playback }),
    [playlist, currentIndex, playback],
  );
  if (!track) return { track: null, title: "No media", episodeTone: null };

  const info = anilistInfo[track.source];
  const heading = nowPlayingHeading(track, playlist[currentIndex]);
  const episodeTone =
    anilistLoggedIn && info?.inList && info.effectiveEpisode != null
      ? anilistEpisodeTone(info.effectiveEpisode, info.progress ?? null, {
          aboveCurrent: false,
          isCurrent: true,
        })
      : null;
  return {
    track,
    title: displayTitle(heading.title, info?.names, titleLanguage),
    episodeLabel: heading.episodeLabel,
    subtitle: heading.subtitle,
    episodeTone,
  };
}
