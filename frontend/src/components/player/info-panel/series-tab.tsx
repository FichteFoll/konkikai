import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { Pencil } from "lucide-react";
import { AnilistIcon } from "@/components/player/anilist-icon";
import { AnilistMappingDialog } from "@/components/player/playlist/anilist-mapping-dialog";
import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import { Button } from "@/components/ui/button";
import type { AnilistMediaDetails } from "@/lib/player/api";
import { anilistFormatLabel } from "@/lib/player/anilist-ref";
import { formatScore } from "@/lib/player/anilist-score";
import { displayTitle } from "@/lib/player/anilist-title-language";
import { openExternalSync } from "@/lib/player/open-external";
import { openScoreDialog } from "@/lib/player/score-dialog-request";
import {
  airingStatusLabel,
  detailsTitle,
  episodeOfLabel,
  listProgressLabel,
  seasonLabel,
  seriesState,
  type SeriesState,
  untilLabel,
} from "@/lib/player/series-details";
import { usePlayerStore } from "@/lib/player/store";
import type { MediaItem } from "@/lib/player/types";
import { useAnilistMediaDetails } from "@/lib/player/use-anilist-media-details";
import { useClock } from "@/lib/player/use-clock";

/** AniList details of the current item's match. */
export function SeriesTab({
  anilistInfo,
  anilistLoggedIn,
}: {
  anilistInfo: Record<string, AnilistRowInfo>;
  anilistLoggedIn: boolean;
}) {
  const item = usePlayerStore((s) => s.playlist[s.currentIndex]);
  const info = item ? anilistInfo[item.source] : undefined;
  const state = seriesState(item?.source ?? null, info);
  const { details, failure } = useAnilistMediaDetails(
    state === "matched" ? info?.mediaId : undefined,
  );
  const [mappingSource, setMappingSource] = useState<string | null>(null);

  return (
    <>
      {state === "matched" && item && info ? (
        <div className="flex flex-col gap-3 p-3">
          <SeriesHeader item={item} info={info} details={details} />
          {details ? (
            <SeriesFacts details={details} info={info} anilistLoggedIn={anilistLoggedIn} />
          ) : (
            <p className="text-sm text-muted-foreground">
              {failure === null
                ? "Loading details…"
                : failure.rateLimited
                  ? "AniList is rate limited"
                  : "Details unavailable"}
            </p>
          )}
        </div>
      ) : (
        <SeriesEmptyState state={state} onMatch={() => item && setMappingSource(item.source)} />
      )}
      {mappingSource !== null && (
        <AnilistMappingDialog source={mappingSource} onClose={() => setMappingSource(null)} />
      )}
    </>
  );
}

function SeriesEmptyState({ state, onMatch }: { state: SeriesState; onMatch: () => void }) {
  switch (state) {
    case "matched":
      return null;
    case "none":
      return <p className="p-3 text-sm text-muted-foreground">Nothing is playing</p>;
    case "pending":
      return <p className="p-3 text-sm text-muted-foreground">Looking up on AniList…</p>;
    case "unmatchable":
      return <p className="p-3 text-sm text-muted-foreground">URLs are not matched on AniList</p>;
    case "unmatched":
      return (
        <div className="flex flex-col items-start gap-3 p-3">
          <p className="text-sm text-muted-foreground">No AniList match</p>
          <Button type="button" variant="outline" size="sm" onClick={onMatch}>
            Match manually
          </Button>
        </div>
      );
  }
}

/** Key visual, title, format and season, and the synopsis once the details are there. */
function SeriesHeader({
  item,
  info,
  details,
}: {
  item: MediaItem;
  info: AnilistRowInfo;
  details: AnilistMediaDetails | null;
}) {
  const language = usePlayerStore((s) => s.anilistTitleLanguage);
  const keyVisual = details?.keyVisual ?? info.coverImage;
  const title = details
    ? detailsTitle(details.title, language)
    : displayTitle(item.title, info.names, language);
  const meta = details
    ? [anilistFormatLabel(details.format), seasonLabel(details.season, details.seasonYear)]
        .filter(Boolean)
        .join(" · ")
    : "";

  return (
    <div className="flex items-start gap-3">
      {keyVisual && (
        <img
          src={keyVisual}
          alt=""
          className="aspect-[2/3] w-24 shrink-0 rounded-md object-cover"
          loading="lazy"
        />
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <p className="text-base font-semibold leading-snug">{title}</p>
        {meta && <p className="text-xs text-muted-foreground">{meta}</p>}
        {details?.synopsis && <Synopsis key={details.id} text={details.synopsis} />}
      </div>
    </div>
  );
}

/** The synopsis, clamped to six lines with a More/Less toggle when it overflows. */
function Synopsis({ text }: { text: string }) {
  const [expanded, setExpanded] = useState(false);
  const [overflows, setOverflows] = useState(false);
  const ref = useRef<HTMLParagraphElement>(null);

  // Measured only while clamped; the clamp's own overflow decides whether the toggle is needed.
  useEffect(() => {
    const el = ref.current;
    if (!el || expanded) return;
    const observer = new ResizeObserver(() => setOverflows(el.scrollHeight > el.clientHeight));
    observer.observe(el);
    return () => observer.disconnect();
  }, [text, expanded]);

  return (
    <div className="mt-1 text-sm">
      <p ref={ref} className={expanded ? "whitespace-pre-line" : "line-clamp-6 whitespace-pre-line"}>
        {text}
      </p>
      {(overflows || expanded) && (
        <button
          type="button"
          className="mt-1 text-xs font-medium text-muted-foreground hover:text-foreground"
          aria-expanded={expanded}
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? "Less" : "More"}
        </button>
      )}
    </div>
  );
}

function SeriesFacts({
  details,
  info,
  anilistLoggedIn,
}: {
  details: AnilistMediaDetails;
  info: AnilistRowInfo;
  anilistLoggedIn: boolean;
}) {
  const language = usePlayerStore((s) => s.anilistTitleLanguage);
  const nextAiring = details.nextAiring;
  const now = useClock(nextAiring !== null, 60_000);
  const total = details.episodes ?? info.episodes;
  const episode = [
    episodeOfLabel(info.effectiveEpisode, total),
    airingStatusLabel(details.status),
    nextAiring && `Ep ${nextAiring.episode} ${untilLabel(nextAiring.airingAt - now / 1000)}`,
  ]
    .filter(Boolean)
    .join(" · ");
  const onList = anilistLoggedIn && info.inList;
  const progress = onList ? listProgressLabel(info.progress, total, info.status) : "";

  const openOnAnilist = (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    openExternalSync(details.siteUrl);
  };

  return (
    <>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-sm">
        <Fact label="Episode">{episode}</Fact>
        <Fact label="Progress">{progress}</Fact>
        <Fact label="Your score">
          {onList && info.mediaId != null && (
            <OwnScore
              info={info}
              mediaId={info.mediaId}
              title={detailsTitle(details.title, language)}
            />
          )}
        </Fact>
        <Fact label="Average score">
          {details.averageScore != null && `${details.averageScore}%`}
        </Fact>
        <Fact label="Studio">{details.studios.join(", ")}</Fact>
        <Fact label="Genres">
          {details.genres.length > 0 && (
            <ul className="flex flex-wrap gap-1">
              {details.genres.map((genre) => (
                <li key={genre} className="rounded-full bg-secondary px-2 py-0.5 text-xs">
                  {genre}
                </li>
              ))}
            </ul>
          )}
        </Fact>
        <Fact label="Also known as">{details.synonyms.join(", ")}</Fact>
      </dl>
      <a
        href={details.siteUrl}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-center gap-1.5 self-start text-sm font-medium underline-offset-4 hover:underline"
        onClick={openOnAnilist}
      >
        <AnilistIcon className="size-4" />
        Open on AniList
      </a>
    </>
  );
}

/** The user's own score in their format, opening the score dialog to change it. */
function OwnScore({
  info,
  mediaId,
  title,
}: {
  info: AnilistRowInfo;
  mediaId: number;
  title: string;
}) {
  const label =
    info.score && info.scoreFormat ? formatScore(info.score, info.scoreFormat) : "Not scored";
  return (
    <button
      type="button"
      className="inline-flex items-center gap-1.5 underline-offset-4 hover:underline"
      aria-label={`Your score: ${label}. Change it`}
      onClick={() => openScoreDialog({ mediaId, title })}
    >
      {label}
      <Pencil className="size-3.5 text-muted-foreground" aria-hidden />
    </button>
  );
}

/** One row of the facts list, omitted when it has nothing to show. */
function Fact({ label, children }: { label: string; children: ReactNode }) {
  if (!children) return null;
  return (
    <>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}
