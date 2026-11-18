import { cn } from "@/lib/utils";
import { anilistFormatLabel } from "@/lib/player/anilist-ref";

/** Fields shared by AniList search cards and watching-next show previews. */
export type AnilistMediaCardModel = {
  id: number;
  title: string;
  coverImage?: string | null;
  format?: string | null;
  seasonYear?: number | null;
  episodes?: number | null;
  synopsis?: string | null;
};

export function mediaCardMeta(card: AnilistMediaCardModel): string {
  return [
    anilistFormatLabel(card.format),
    card.seasonYear ?? "",
    card.episodes != null ? `${card.episodes} eps` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Compact cover + title card used in Progress and Search flows. */
export function AnilistMediaCard({
  card,
  selected,
  disabled,
  onClick,
  accessory,
  className,
}: {
  card: AnilistMediaCardModel;
  selected?: boolean;
  disabled?: boolean;
  onClick?: () => void;
  accessory?: React.ReactNode;
  className?: string;
}) {
  const body = (
    <>
      {card.coverImage ? (
        <img
          src={card.coverImage}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          className="aspect-[2/3] w-16 shrink-0 rounded-md bg-muted object-cover"
        />
      ) : (
        <div className="aspect-[2/3] w-16 shrink-0 rounded-md bg-muted" />
      )}
      <div className="min-w-0 flex-1">
        <p className="line-clamp-2 text-sm font-medium">{card.title || "Untitled"}</p>
        <p className="mt-0.5 text-xs text-muted-foreground">{mediaCardMeta(card)}</p>
        {card.synopsis ? (
          <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">{card.synopsis}</p>
        ) : null}
        {accessory}
      </div>
    </>
  );

  if (onClick) {
    return (
      <button
        type="button"
        disabled={disabled}
        onClick={onClick}
        className={cn(
          "flex w-full gap-3 rounded-xl border border-border bg-secondary/30 p-2 text-left transition-colors hover:bg-secondary disabled:opacity-60",
          selected && "border-playing ring-2 ring-playing/40",
          className,
        )}
      >
        {body}
      </button>
    );
  }

  return (
    <div
      className={cn(
        "flex gap-3 rounded-xl border border-border bg-secondary/30 p-2",
        selected && "border-playing ring-2 ring-playing/40",
        className,
      )}
    >
      {body}
    </div>
  );
}
