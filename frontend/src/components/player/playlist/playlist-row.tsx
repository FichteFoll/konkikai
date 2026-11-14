import {
  memo,
  useCallback,
  type ComponentType,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { Check, GripVertical, ListPlus, Play, Plus, Trash2 } from "lucide-react";
import { AnilistIcon } from "@/components/player/anilist-icon";
import { MediaLinksMenu } from "@/components/player/media-links-menu";
import type { PathAdd } from "@/lib/player/playlist-edits";
import { MarkerLine } from "@/components/player/playlist/marker-rows";
import { SWIPE_THRESHOLD, useRowGestures } from "@/components/player/playlist/use-row-gestures";
import {
  ANILIST_TONE_CLASS,
  episodeNumberFromLabel,
  type AnilistListTone,
} from "@/lib/player/anilist-tones";
import { formatTime, isNetworkMediaPath, isResolvableVideoUrl } from "@/lib/player/format";
import { parsePlaylistMarker } from "@/lib/player/playlist-markers";
import { swipeActionFor, swipeRevealLabel, type SwipeActionId } from "@/lib/player/swipe-actions";
import type { MediaItem } from "@/lib/player/types";
import { seriesTitleForAnilist } from "@/lib/player/use-anilist-sync";
import { cn } from "@/lib/utils";

const RowMenu = memo(function RowMenu({
  title,
  anilistQuery,
  anilistMediaId,
  anilistUsername,
  afterEpisode,
  onEdit,
  onFixMatch,
  markWatchedEpisode,
  onMarkWatched,
  onRemove,
  onResetSwipe,
  onAddPath,
  onAddMarker,
  isMarker,
  isSection,
  missingLocal,
  partialLocal,
  sourceName,
  onDownload,
}: {
  title: string;
  anilistQuery: string;
  anilistMediaId?: number | null;
  anilistUsername?: string;
  afterEpisode?: number | null;
  onEdit: () => void;
  onFixMatch?: () => void;
  markWatchedEpisode?: number;
  onMarkWatched?: () => void;
  onRemove: () => void;
  onResetSwipe: () => void;
  onAddPath?: (path: string) => PathAdd;
  onAddMarker: () => void;
  isMarker: boolean;
  isSection: boolean;
  missingLocal: boolean;
  partialLocal: boolean;
  sourceName: string;
  onDownload?: () => void;
}) {
  return (
    <MediaLinksMenu
      label={title}
      anilistQuery={anilistQuery}
      anilistMediaId={anilistMediaId}
      anilistUsername={anilistUsername}
      afterEpisode={afterEpisode}
      onAddPath={onAddPath}
      onAddMarker={onAddMarker}
      onEdit={onEdit}
      onFixMatch={onFixMatch}
      markWatchedEpisode={markWatchedEpisode}
      onMarkWatched={onMarkWatched}
      editLabel={isSection ? "Rename group" : undefined}
      onRemove={onRemove}
      onResetSwipe={onResetSwipe}
      showLookups={!isMarker}
      triggerClassName={
        isMarker
          ? "inline-flex h-7 w-11 shrink-0 items-center justify-center rounded-lg text-muted-foreground opacity-80 transition-opacity hover:bg-secondary hover:text-foreground"
          : undefined
      }
      missingLocal={missingLocal}
      partialLocal={partialLocal}
      sourceName={sourceName}
      onDownload={onDownload}
    />
  );
});

const SWIPE_ICONS: Record<Exclude<SwipeActionId, "none">, ComponentType<{ className?: string }>> = {
  playNext: ListPlus,
  toggleSelect: Check,
  remove: Trash2,
  playNow: Play,
  openAnilist: AnilistIcon,
  addNextEpisode: Plus,
};

/** Panel uncovered by the sliding row: on the left side for a right swipe, and vice versa. */
function SwipeReveal({
  action,
  side,
  offset,
  label,
  selected,
}: {
  action: SwipeActionId;
  side: "left" | "right";
  offset: number;
  label: string;
  selected: boolean;
}) {
  if (action === "none") return null;
  const Icon = SWIPE_ICONS[action];
  const shown = side === "left" ? offset > 24 : offset < -24;
  return (
    <div
      className={cn(
        "pointer-events-none absolute inset-y-0 z-0 flex w-16 flex-col items-center justify-center gap-0.5",
        side === "left" ? "left-0" : "right-0",
        action === "remove"
          ? "bg-destructive/40 text-destructive"
          : action === "toggleSelect" && selected
            ? "bg-muted text-muted-foreground"
            : "bg-playing/40 text-playing",
      )}
      aria-hidden
      style={{
        opacity: shown ? Math.min(1, Math.abs(offset) / SWIPE_THRESHOLD) : 0,
      }}
    >
      <Icon className="size-4" />
      <span className="text-[9px] font-semibold tracking-wide uppercase">{label}</span>
    </div>
  );
}

export const PlaylistRow = memo(function PlaylistRow({
  item,
  index,
  active,
  playing,
  selecting,
  selected,
  onPlay,
  onRemove,
  onEdit,
  onFixMatch,
  markWatchedEpisode,
  onMarkWatched,
  onDownload,
  onGripPointerDown,
  onToggleSelect,
  onShiftSelect,
  swipeLeft,
  swipeRight,
  queueAction,
  onSwipeAction,
  /** When set, this row follows a shared multi-select swipe offset (selection-wide actions only). */
  sharedSwipeOffset,
  sharedSwiping,
  onSharedSwipeOffset,
  anilistUsername = "",
  anilistMediaId = null,
  anilistCoverUrl = null,
  anilistTitleToneClass = null as AnilistListTone,
  anilistEpisodeToneClass = null as AnilistListTone,
  anilistEpisodeTooltip,
  anilistTitleTooltip,
  episodeOrderWarning = false,
  missingLocal = false,
  partialLocal = false,
  onAddAfterRow,
  onAddMarker,
  inSection = false,
  hidden = false,
  collapsed = false,
  sectionSize = 0,
  onToggleSection,
}: {
  item: MediaItem;
  index: number;
  active: boolean;
  playing: boolean;
  selecting: boolean;
  selected: boolean;
  onPlay: (index: number) => void;
  onRemove: (id: string) => void;
  onEdit: (item: MediaItem) => void;
  /** Open the AniList mapping dialog for this entry. */
  onFixMatch: (item: MediaItem) => void;
  /** AniList episode this row can be marked watched at; unset when there is nothing to mark. */
  markWatchedEpisode?: number;
  onMarkWatched: (item: MediaItem) => void;
  /** Open the picker of files to download for this entry's episode. */
  onDownload: (item: MediaItem) => void;
  onGripPointerDown: (index: number, event: ReactPointerEvent<HTMLButtonElement>) => void;
  onToggleSelect: (id: string) => void;
  /** Shift+click — enter multi-select or extend a range. */
  onShiftSelect: (id: string) => void;
  /** Configured swipe actions; the row resolves which of them apply to it. */
  swipeLeft: SwipeActionId;
  swipeRight: SwipeActionId;
  /** Play next queues above the separator for this row: "Queue" instead of "Next". */
  queueAction: boolean;
  onSwipeAction: (action: SwipeActionId, id: string) => void;
  sharedSwipeOffset?: number;
  sharedSwiping?: boolean;
  onSharedSwipeOffset?: (offset: number, swiping: boolean) => void;
  anilistUsername?: string;
  /** Matched AniList media id, so that the menu opens this season instead of a title search. */
  anilistMediaId?: number | null;
  anilistCoverUrl?: string | null;
  anilistTitleToneClass?: AnilistListTone;
  anilistEpisodeToneClass?: AnilistListTone;
  anilistEpisodeTooltip?: string;
  anilistTitleTooltip?: string;
  /** Same-show episode appears out of order relative to others in the playlist. */
  episodeOrderWarning?: boolean;
  /** True when basename is not under mediaSearchDirectories (local only). */
  missingLocal?: boolean;
  /** True when the local file is an unfinished download that can be resumed. */
  partialLocal?: boolean;
  onAddAfterRow?: (id: string, path: string) => PathAdd;
  /** Open the add-marker dialog for the slot below `index`. */
  onAddMarker: (index: number) => void;
  /** Row sits inside a named playlist section. */
  inSection?: boolean;
  /** Row is hidden by the playlist filter or a collapsed section. */
  hidden?: boolean;
  /** Section marker rows: whether their section is collapsed. */
  collapsed?: boolean;
  /** Section marker rows: number of rows in their section that match the filter. */
  sectionSize?: number;
  onToggleSection?: (index: number) => void;
}) {
  const episodeLabelTitle =
    [
      episodeOrderWarning ? "Episode order for this show looks wrong in the playlist" : "",
      anilistEpisodeTooltip ?? "",
    ]
      .filter(Boolean)
      .join("\n") || undefined;
  const copyLabel = [item.title, item.episodeLabel].filter(Boolean).join(" · ");
  const showPartial = partialLocal && !missingLocal;

  const handleEdit = useCallback(() => onEdit(item), [onEdit, item]);
  const handleFixMatch = useCallback(() => onFixMatch(item), [onFixMatch, item]);
  const handleMarkWatched = useCallback(() => onMarkWatched(item), [onMarkWatched, item]);
  const handleDownload = useCallback(() => onDownload(item), [onDownload, item]);
  const handleRemove = useCallback(() => onRemove(item.id), [onRemove, item.id]);
  const handleAddPath = useCallback(
    (path: string) => onAddAfterRow?.(item.id, path) ?? null,
    [onAddAfterRow, item.id],
  );
  const handleAddMarker = useCallback(() => onAddMarker(index), [onAddMarker, index]);
  const marker = parsePlaylistMarker(item.source);
  const handleToggleSection = useCallback(() => onToggleSection?.(index), [onToggleSection, index]);

  const swipeRow = {
    isMarker: marker != null,
    hasEpisode: episodeNumberFromLabel(item.episodeLabel) != null,
  };
  const leftAction = swipeActionFor(swipeLeft, swipeRow);
  const rightAction = swipeActionFor(swipeRight, swipeRow);
  const revealRow = { selected, queue: queueAction };
  const leftLabel = swipeRevealLabel(leftAction, revealRow);
  const rightLabel = swipeRevealLabel(rightAction, revealRow);
  const swipeHints = [
    rightAction !== "none" ? `Swipe right for ${rightLabel}` : "",
    leftAction !== "none" ? `Swipe left for ${leftLabel}` : "",
  ].filter(Boolean);

  const { handlers, resetSwipe, offset, animating } = useRowGestures({
    id: item.id,
    copyLabel,
    playable: !marker,
    selecting,
    selected,
    swipeLeft: leftAction,
    swipeRight: rightAction,
    sharedSwipeOffset,
    sharedSwiping,
    onSharedSwipeOffset,
    onPlay: () => onPlay(index),
    onToggleSelect: () => onToggleSelect(item.id),
    onShiftSelect: () => onShiftSelect(item.id),
    onSwipeLeft: () => onSwipeAction(leftAction, item.id),
    onSwipeRight: () => onSwipeAction(rightAction, item.id),
  });

  const sheetStyle: CSSProperties = {
    transform: offset ? `translate3d(${offset}px, 0, 0)` : undefined,
    transition: animating ? "transform 160ms ease" : undefined,
  };

  const meta = item.subtitle || item.artist || "";
  const dur = item.duration > 0 ? formatTime(item.duration) : "";
  const sub = [meta, dur].filter(Boolean).join(" · ");

  return (
    <li
      data-playlist-index={index}
      className={cn(
        "group relative overflow-hidden rounded-xl bg-background select-none",
        hidden && "hidden",
        selecting && selected && "ring-1 ring-inset ring-playing/50",
      )}
    >
      <SwipeReveal
        action={rightAction}
        side="left"
        offset={offset}
        label={rightLabel}
        selected={selected}
      />
      <SwipeReveal
        action={leftAction}
        side="right"
        offset={offset}
        label={leftLabel}
        selected={selected}
      />

      <div
        style={sheetStyle}
        className={cn(
          "relative z-10 flex items-center gap-1 overflow-hidden pr-1",
          inSection ? "pl-4" : "pl-1",
          marker ? "py-0.5" : "py-1.5",
          selecting && selected ? "bg-playing/10" : active ? "bg-secondary" : "bg-background",
        )}
      >
        {inSection ? (
          <span
            aria-hidden
            className="pointer-events-none absolute inset-y-1.5 left-1.5 z-[1] w-0.5 rounded-full bg-playing/50"
          />
        ) : null}
        {anilistCoverUrl ? (
          <span
            aria-hidden
            className="pointer-events-none absolute inset-y-0 left-0 right-0 z-0 overflow-hidden"
          >
            <span
              className="absolute inset-y-0 right-0 w-[min(50%,9rem)] bg-cover bg-center opacity-[0.28] dark:opacity-[0.34]"
              style={{
                backgroundImage: `url(${anilistCoverUrl})`,
                WebkitMaskImage: "linear-gradient(to left, black 55%, transparent 100%)",
                maskImage: "linear-gradient(to left, black 55%, transparent 100%)",
              }}
            />
          </span>
        ) : null}
        <button
          type="button"
          className={cn(
            "relative z-[1] inline-flex w-11 shrink-0 touch-none items-center justify-center rounded-lg text-muted-foreground active:bg-secondary/80",
            marker ? "h-7" : "h-11",
            selecting && selected && "text-playing",
          )}
          aria-label={
            selecting
              ? "Drag selected items to reorder"
              : marker?.kind === "section"
                ? "Drag to move the section with its items. Long-press to select multiple."
                : "Drag to reorder. Long-press to select multiple."
          }
          style={{ touchAction: "none" }}
          onPointerDown={(e) => onGripPointerDown(index, e)}
        >
          <GripVertical className={marker ? "size-4" : "size-5"} />
        </button>

        <div
          className="relative z-[1] flex min-w-0 flex-1 touch-pan-y select-none items-center gap-1"
          {...handlers}
          title={
            marker
              ? item.source
              : selecting
                ? [
                    "Tap row to toggle",
                    "Long-press for range select",
                    ...swipeHints,
                    "Clear exits multi-select",
                  ].join(" · ")
                : [
                    "Double-click to play",
                    ...swipeHints,
                    "Long-press to copy title",
                    "Shift+click to multi-select",
                  ].join(" · ")
          }
        >
          {marker ? (
            <MarkerLine
              marker={marker}
              collapsed={collapsed}
              sectionSize={sectionSize}
              onToggle={handleToggleSection}
            />
          ) : (
            <div className="min-w-0 flex-1 py-1.5 text-left">
              <div className="flex min-w-0 items-baseline gap-1.5 overflow-hidden">
                <span
                  className={cn(
                    "min-w-0 truncate text-sm font-medium",
                    // Priority: missing local (red) > partial (amber) > network purple > anilist > default
                    missingLocal
                      ? "text-red-500 dark:text-red-400"
                      : showPartial
                        ? "text-amber-600 dark:text-amber-400"
                        : isNetworkMediaPath(item.source) && !isResolvableVideoUrl(item.source)
                          ? "text-purple-400"
                          : anilistTitleToneClass
                            ? ANILIST_TONE_CLASS[anilistTitleToneClass]
                            : active
                              ? "text-foreground"
                              : "text-foreground/90",
                  )}
                  title={
                    missingLocal
                      ? `${item.title} — not found under media directories (⋯ → Download)`
                      : showPartial
                        ? `${item.title} - partially downloaded; playing it resumes the download (⋯ → Resume download)`
                        : [item.title, anilistTitleTooltip].filter(Boolean).join("\n")
                  }
                >
                  {item.title}
                </span>
                {item.episodeLabel ? (
                  <span
                    className={cn(
                      "shrink-0 font-mono text-xs font-semibold tabular-nums",
                      anilistEpisodeToneClass
                        ? ANILIST_TONE_CLASS[anilistEpisodeToneClass]
                        : "text-muted-foreground",
                    )}
                    title={episodeLabelTitle}
                  >
                    {item.episodeLabel}
                    {episodeOrderWarning ? (
                      <span className="ml-0.5 font-sans" aria-label="out of order">
                        ⚠️
                      </span>
                    ) : null}
                  </span>
                ) : null}
                {showPartial ? (
                  <span
                    className="shrink-0 self-center rounded-full border border-amber-500/60 bg-amber-500/10 px-1.5 text-[10px] font-semibold uppercase leading-4 tracking-wide text-amber-600 dark:text-amber-400"
                    title="Partially downloaded; playing it resumes the download"
                  >
                    partial
                  </span>
                ) : null}
                {playing && active ? (
                  <span className="shrink-0 text-[10px] font-medium tracking-widest text-playing uppercase">
                    Now
                  </span>
                ) : null}
              </div>
              {sub ? (
                <p className="truncate text-xs text-muted-foreground" title={item.source}>
                  {sub}
                </p>
              ) : null}
            </div>
          )}

          {!selecting ? (
            <RowMenu
              key={`rm-${item.id}-${missingLocal ? "miss" : partialLocal ? "partial" : "ok"}`}
              title={item.title}
              anilistQuery={seriesTitleForAnilist(item)}
              anilistMediaId={anilistMediaId}
              afterEpisode={episodeNumberFromLabel(item.episodeLabel)}
              onEdit={handleEdit}
              onFixMatch={marker ? undefined : handleFixMatch}
              markWatchedEpisode={markWatchedEpisode}
              onMarkWatched={marker || markWatchedEpisode == null ? undefined : handleMarkWatched}
              onRemove={handleRemove}
              onResetSwipe={resetSwipe}
              anilistUsername={anilistUsername}
              onAddPath={onAddAfterRow ? handleAddPath : undefined}
              onAddMarker={handleAddMarker}
              isMarker={marker != null}
              isSection={marker?.kind === "section"}
              missingLocal={missingLocal}
              partialLocal={showPartial}
              sourceName={item.source}
              onDownload={marker ? undefined : handleDownload}
            />
          ) : null}
        </div>
      </div>
    </li>
  );
});
