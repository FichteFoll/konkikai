import { useMemo } from "react";
import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import { useUntrustedSources } from "@/components/player/playlist/use-untrusted-sources";
import { displayTitle, type AnilistTitleLanguage } from "@/lib/player/anilist-title-language";
import { usePlayerStore } from "@/lib/player/store";
import type { MediaItem } from "@/lib/player/types";
import { upNext, type UpNextEnd } from "@/lib/player/up-next";

/** The playlist items that follow the current one until playback stops. */
export function UpNextTab({ anilistInfo }: { anilistInfo: Record<string, AnilistRowInfo> }) {
  const playlist = usePlayerStore((s) => s.playlist);
  const playlistPaths = usePlayerStore((s) => s.playlistPaths);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const language = usePlayerStore((s) => s.anilistTitleLanguage);
  const isUntrusted = useUntrustedSources(playlist);
  const next = useMemo(
    () => upNext(playlistPaths, currentIndex, isUntrusted),
    [playlistPaths, currentIndex, isUntrusted],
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
      <ol className="flex flex-col gap-2">
        {indices.map((index) => {
          const item = playlist[index];
          if (!item) return null;
          return (
            <UpNextItem
              key={item.id}
              item={item}
              info={anilistInfo[item.source]}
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
  language,
  stopsBefore,
}: {
  item: MediaItem;
  info: AnilistRowInfo | undefined;
  language: AnilistTitleLanguage;
  stopsBefore: boolean;
}) {
  return (
    <li className="flex items-center gap-3">
      {info?.coverImage ? (
        <img
          src={info.coverImage}
          alt=""
          loading="lazy"
          className="size-10 shrink-0 rounded object-cover object-[center_25%]"
        />
      ) : null}
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2">
          <span className="min-w-0 flex-1 truncate text-sm font-medium">
            {displayTitle(item.title, info?.names, language)}
          </span>
          {item.episodeLabel ? (
            <span className="shrink-0 font-mono text-xs font-semibold tabular-nums text-muted-foreground">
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
