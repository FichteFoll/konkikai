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
import { openScoreDialog } from "@/lib/player/score-dialog-request";
import { MarkerLine } from "@/components/player/playlist/marker-rows";
import { SWIPE_THRESHOLD, useRowGestures } from "@/components/player/playlist/use-row-gestures";
import {
  ANILIST_TONE_CLASS,
  episodeNumberFromLabel,
  type AnilistListTone,
} from "@/lib/player/anilist-tones";
import { formatTime, isNetworkMediaPath, isResolvableVideoUrl } from "@/lib/player/format";
import { parsePlaylistMarker } from "@/lib/player/playlist-markers";
import { domainOf } from "@/lib/player/trusted-domains";
import { swipeActionFor, swipeRevealLabel, type SwipeActionId } from "@/lib/player/swipe-actions";
import type { MediaItem } from "@/lib/player/types";
import { seriesTitleForAnilist } from "@/lib/player/use-anilist-sync";
import { cn } from "@/lib/utils";

const RowMenu = memo(function RowMenu({
  title,
  anilistSource,
  imdbQuery,
  anilistMediaId,
  anilistUsername,
  afterEpisode,
  anilistNextFollows,
  anilistNextEpisode,
  onEdit,
  onFixMatch,
  markWatchedEpisode,
  onMarkWatched,
  onScore,
  onRemove,
  onResetSwipe,
  onAddPath,
  onAddMarker,
  isMarker,
  isSection,
  missingLocal,
  sftpConfigured,
  partialLocal,
  sourceName,
  onDownload,
  untrustedDomain,
  onTrustDomain,
}: {
  title: string;
  anilistSource: string;
  imdbQuery: string;
  anilistMediaId?: number | null;
  anilistUsername?: string;
  afterEpisode?: number | null;
  anilistNextFollows: boolean;
  anilistNextEpisode: number | null;
  onEdit: () => void;
  onFixMatch?: () => void;
  markWatchedEpisode?: number;
  onMarkWatched?: () => void;
  onScore?: () => void;
  onRemove: () => void;
  onResetSwipe: () => void;
  onAddPath?: (path: string) => PathAdd;
  onAddMarker: () => void;
  isMarker: boolean;
  isSection: boolean;
  missingLocal: boolean;
  sftpConfigured?: boolean;
  partialLocal: boolean;
  sourceName: string;
  onDownload?: () => void;
  untrustedDomain?: string | null;
  onTrustDomain?: () => void;
}) {
  return (
    <MediaLinksMenu
      label={title}
      anilistSource={anilistSource}
      imdbQuery={imdbQuery}
      anilistMediaId={anilistMediaId}
      anilistUsername={anilistUsername}
      afterEpisode={afterEpisode}
      anilistNextFollows={anilistNextFollows}
      anilistNextEpisode={anilistNextEpisode}
      onAddPath={onAddPath}
      onAddMarker={onAddMarker}
      onEdit={onEdit}
      onFixMatch={onFixMatch}
      markWatchedEpisode={markWatchedEpisode}
      onMarkWatched={onMarkWatched}
      onScore={onScore}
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
      sftpConfigured={sftpConfigured}
      partialLocal={partialLocal}
      sourceName={sourceName}
      onDownload={onDownload}
      untrustedDomain={untrustedDomain}
      onTrustDomain={onTrustDomain}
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

const LOCAL_FILE_BADGE_CLASS =
  "shrink-0 self-center rounded-full border px-1.5 text-[10px] font-semibold uppercase leading-4 tracking-wide";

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
  scoreMediaId = null,
  anilistNextFollows = false,
  anilistNextEpisode = null,
  anilistCoverUrl = null,
  displayTitle = item.title,
  anilistTitleToneClass = null as AnilistListTone,
  anilistEpisodeToneClass = null as AnilistListTone,
  anilistEpisodeTooltip,
  anilistTitleTooltip,
  episodeOrderWarning = false,
  missingLocal = false,
  sftpConfigured = false,
  partialLocal = false,
  untrusted = false,
  onTrustDomain,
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
  /** Matched AniList media id; the menu's AniList entry and the "Open AniList" swipe apply only when set. */
  anilistMediaId?: number | null;
  /** AniList media id this row's menu scores; unset when there is nothing to score. */
  scoreMediaId?: number | null;
  /** The episode after the AniList progress is the one after this row. */
  anilistNextFollows?: boolean;
  /** The episode after the AniList progress of this row's show, when known. */
  anilistNextEpisode?: number | null;
  anilistCoverUrl?: string | null;
  /** Title shown for the row: the parsed title or the matched AniList name. */
  displayTitle?: string;
  anilistTitleToneClass?: AnilistListTone;
  anilistEpisodeToneClass?: AnilistListTone;
  anilistEpisodeTooltip?: string;
  anilistTitleTooltip?: string;
  /** Same-show episode appears out of order relative to others in the playlist. */
  episodeOrderWarning?: boolean;
  /** True when basename is not under the media directories (local only). */
  missingLocal?: boolean;
  sftpConfigured?: boolean;
  /** True when the local file is an unfinished download that can be resumed. */
  partialLocal?: boolean;
  /** URL on a domain that is not trusted: opens only when picked in this client. */
  untrusted?: boolean;
  /** Add the domain of this row's URL to the trusted domains; unset for LAN clients. */
  onTrustDomain?: (domain: string) => void;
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
  const copyLabel = [displayTitle, item.episodeLabel].filter(Boolean).join(" · ");
  const showPartial = partialLocal && !missingLocal;

  const handleEdit = useCallback(() => onEdit(item), [onEdit, item]);
  const handleFixMatch = useCallback(() => onFixMatch(item), [onFixMatch, item]);
  const handleMarkWatched = useCallback(() => onMarkWatched(item), [onMarkWatched, item]);
  const handleScore = useCallback(() => {
    if (scoreMediaId != null) openScoreDialog({ mediaId: scoreMediaId, title: displayTitle });
  }, [scoreMediaId, displayTitle]);
  const handleDownload = useCallback(() => onDownload(item), [onDownload, item]);
  const handleRemove = useCallback(() => onRemove(item.id), [onRemove, item.id]);
  const handleAddPath = useCallback(
    (path: string) => onAddAfterRow?.(item.id, path) ?? null,
    [onAddAfterRow, item.id],
  );
  const handleAddMarker = useCallback(() => onAddMarker(index), [onAddMarker, index]);
  const marker = parsePlaylistMarker(item.source);
  const handleToggleSection = useCallback(() => onToggleSection?.(index), [onToggleSection, index]);
  const untrustedDomain = untrusted ? domainOf(item.source) : null;
  const handleTrustDomain = useCallback(() => {
    if (untrustedDomain) onTrustDomain?.(untrustedDomain);
  }, [onTrustDomain, untrustedDomain]);

  const swipeRow = {
    isMarker: marker != null,
    hasEpisode: episodeNumberFromLabel(item.episodeLabel) != null,
    hasAnilistId: anilistMediaId != null,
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
      aria-current={active ? "true" : undefined}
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
                    // Priority: network purple > anilist > default
                    isNetworkMediaPath(item.source) && !isResolvableVideoUrl(item.source)
                      ? "text-purple-400"
                      : anilistTitleToneClass
                        ? ANILIST_TONE_CLASS[anilistTitleToneClass]
                        : active
                          ? "text-foreground"
                          : "text-foreground/90",
                  )}
                  title={[
                    displayTitle,
                    displayTitle === item.title ? "" : item.title,
                    anilistTitleTooltip,
                  ]
                    .filter(Boolean)
                    .join("\n")}
                >
                  {displayTitle}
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
                {missingLocal ? (
                  <span
                    className={cn(
                      LOCAL_FILE_BADGE_CLASS,
                      "border-red-500/60 bg-red-500/10 text-red-600 dark:text-red-400",
                    )}
                    title="Not found under media directories; playing it opens the download picker"
                  >
                    missing
                  </span>
                ) : showPartial ? (
                  <span
                    className={cn(
                      LOCAL_FILE_BADGE_CLASS,
                      "border-amber-500/60 bg-amber-500/10 text-amber-600 dark:text-amber-400",
                    )}
                    title="Partially downloaded; playing it resumes the download"
                  >
                    partial
                  </span>
                ) : null}
                {untrusted ? (
                  <span
                    className={cn(
                      LOCAL_FILE_BADGE_CLASS,
                      "border-purple-500/60 bg-purple-500/10 text-purple-600 dark:text-purple-400",
                    )}
                    title="Not on a trusted domain: opens only when picked here, not when the room switches to it"
                  >
                    untrusted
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
              anilistSource={item.source}
              imdbQuery={seriesTitleForAnilist(item)}
              anilistMediaId={anilistMediaId}
              afterEpisode={episodeNumberFromLabel(item.episodeLabel)}
              anilistNextFollows={anilistNextFollows}
              anilistNextEpisode={anilistNextEpisode}
              onEdit={handleEdit}
              onFixMatch={marker ? undefined : handleFixMatch}
              markWatchedEpisode={markWatchedEpisode}
              onMarkWatched={marker || markWatchedEpisode == null ? undefined : handleMarkWatched}
              onScore={marker || scoreMediaId == null ? undefined : handleScore}
              onRemove={handleRemove}
              onResetSwipe={resetSwipe}
              anilistUsername={anilistUsername}
              onAddPath={onAddAfterRow ? handleAddPath : undefined}
              onAddMarker={handleAddMarker}
              isMarker={marker != null}
              isSection={marker?.kind === "section"}
              missingLocal={missingLocal}
              sftpConfigured={sftpConfigured}
              partialLocal={showPartial}
              sourceName={item.source}
              onDownload={marker ? undefined : handleDownload}
              untrustedDomain={untrustedDomain}
              onTrustDomain={onTrustDomain ? handleTrustDomain : undefined}
            />
          ) : null}
        </div>
      </div>
    </li>
  );
});
