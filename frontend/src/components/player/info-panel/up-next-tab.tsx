import { useMemo } from "react";
import {
  ANILIST_TONE_BAR_CLASS,
  ANILIST_TONE_CLASS,
  anilistTitleTone,
  episodePositionsByMedia,
  rowEpisodeTone,
  type AnilistListTone,
  type EpisodePosition,
} from "@/lib/player/anilist-tones";
import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import { useUntrustedSources } from "@/components/player/playlist/use-untrusted-sources";
import { displayTitle, type AnilistTitleLanguage } from "@/lib/player/anilist-title-language";
import { cn } from "@/lib/utils";
import { usePlayerStore } from "@/lib/player/store";
import type { MediaItem } from "@/lib/player/types";
import { upNext, type UpNextEnd } from "@/lib/player/up-next";

/** The playlist items that follow the current one until playback stops. */
export function UpNextTab({
  anilistInfo,
  anilistLoggedIn,
}: {
  anilistInfo: Record<string, AnilistRowInfo>;
  anilistLoggedIn: boolean;
}) {
  const playlist = usePlayerStore((s) => s.playlist);
  const playlistPaths = usePlayerStore((s) => s.playlistPaths);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const language = usePlayerStore((s) => s.anilistTitleLanguage);
  const isUntrusted = useUntrustedSources(playlist);
  const next = useMemo(
    () => upNext(playlistPaths, currentIndex, isUntrusted),
    [playlistPaths, currentIndex, isUntrusted],
  );

  const positions = useMemo(
    () =>
      anilistLoggedIn
        ? episodePositionsByMedia(playlist, anilistInfo)
        : new Map<number, EpisodePosition[]>(),
    [playlist, anilistInfo, anilistLoggedIn],
  );

  if (!next) return <p className="p-3 text-sm text-muted-foreground">Nothing is playing</p>;

  const { indices, more, end } = next;
  if (indices.length === 0) {
    return (
      <div className="p-3 text-sm text-muted-foreground">
        <p>Playback stops after this item</p>
        <p>{endLabel(end)}</p>
      </div>
    );
  }

  const lastIndex = indices[indices.length - 1];
  // The untrusted URL is the last listed item; past the limit, the end row says it instead.
  const untrustedNoteShown = end.kind === "untrusted" && more === 0;
  return (
    <div className="p-3">
      <ol className="border-t border-border">
        {indices.map((index) => {
          const item = playlist[index];
          if (!item) return null;
          const info = anilistInfo[item.source];
          return (
            <UpNextItem
              key={item.id}
              item={item}
              info={info}
              titleTone={
                anilistLoggedIn && info ? anilistTitleTone(info.inList, info.status, info.matched) : null
              }
              episodeTone={
                anilistLoggedIn ? rowEpisodeTone(info, index, currentIndex, positions) : null
              }
              language={language}
              stopsBefore={untrustedNoteShown && index === lastIndex}
            />
          );
        })}
      </ol>
      {more > 0 ? <p className="mt-2 text-sm text-muted-foreground">+ {more} more</p> : null}
      {untrustedNoteShown ? null : (
        <p className="mt-2 text-sm text-muted-foreground">{endLabel(end)}</p>
      )}
    </div>
  );
}

function UpNextItem({
  item,
  info,
  titleTone,
  episodeTone,
  language,
  stopsBefore,
}: {
  item: MediaItem;
  info: AnilistRowInfo | undefined;
  titleTone: AnilistListTone;
  episodeTone: AnilistListTone;
  language: AnilistTitleLanguage;
  stopsBefore: boolean;
}) {
  const fade = "linear-gradient(to right, transparent, black 40%)";
  return (
    <li className="grid min-h-12 grid-cols-[5px_minmax(0,1fr)_7rem] items-center border-b border-border bg-card">
      <span className={cn("self-stretch", titleTone && ANILIST_TONE_BAR_CLASS[titleTone])} />
      <div className="min-w-0 py-1.5 pl-3">
        <div className="flex items-baseline gap-2">
          <span className="min-w-0 flex-1 truncate text-[15px] font-bold">
            {displayTitle(item.title, info?.names, language)}
          </span>
          {item.episodeLabel ? (
            <span
              className={cn(
                "shrink-0 font-mono text-xs font-semibold tabular-nums",
                episodeTone ? ANILIST_TONE_CLASS[episodeTone] : "text-muted-foreground",
              )}
            >
              {item.episodeLabel}
            </span>
          ) : null}
        </div>
        {item.subtitle ? (
          <p className="truncate text-xs text-muted-foreground">{item.subtitle}</p>
        ) : null}
        {stopsBefore ? (
          <p className="text-xs text-muted-foreground">Playback stops before this untrusted URL</p>
        ) : null}
      </div>
      <span
        className="self-stretch bg-cover filter-[opacity(50%)]"
        style={{
          backgroundImage: info?.coverImage ? `url(${info.coverImage})` : undefined,
          backgroundPosition: "center 25%",
          maskImage: fade,
          WebkitMaskImage: fade,
        }}
      />
    </li>
  );
}

function endLabel(end: UpNextEnd): string {
  switch (end.kind) {
    case "separator":
      return "Stops at a separator";
    case "section":
      return `Stops before section ${end.name}`;
    case "sectionEnd":
      return `End of section ${end.name}`;
    case "playlistEnd":
      return "End of playlist";
    case "untrusted":
      return "Stops before an untrusted URL";
  }
}
