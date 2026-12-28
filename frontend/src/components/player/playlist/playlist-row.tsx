import {
  memo,
  useCallback,
  useRef,
  useState,
  type ComponentType,
  type CSSProperties,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { Check, GripVertical, ListEnd, ListPlus, ListStart, Play, Trash2 } from "lucide-react";
import { AnilistIcon } from "@/components/player/anilist-icon";
import { ListPlusEnd } from "@/components/player/list-plus-end-icon";
import { MediaLinksMenu } from "@/components/player/media-links-menu";
import type { ClientPoint, MenuAnchor } from "@/components/player/menu-parts";
import type { PathAdd } from "@/lib/player/playlist-edits";
import { openScoreDialog } from "@/lib/player/score-dialog-request";
import { MarkerLine } from "@/components/player/playlist/marker-rows";
import { RowText } from "@/components/player/playlist/row-text";
import { SWIPE_THRESHOLD, useRowGestures } from "@/components/player/playlist/use-row-gestures";
import {
  ANILIST_TONE_BAR_CLASS,
  ANILIST_TONE_CLASS,
  episodeNumberFromLabel,
  type AnilistListTone,
} from "@/lib/player/anilist-tones";
import { formatTime, isNetworkMediaPath } from "@/lib/player/format";
import { canMatch } from "@/lib/player/link-match";
import { parsePlaylistMarker } from "@/lib/player/playlist-markers";
import { rowTitleState, urlHost, type RowTitleState } from "@/lib/player/playlist-row-style";
import { domainOf } from "@/lib/player/trusted-domains";
import {
  rowMenuStartsWithPlayback,
  swipeActionFor,
  swipeRevealLabel,
  type SwipeActionId,
} from "@/lib/player/swipe-actions";
import {
  PLAYED_SECTION,
  subplaylistBadges,
  type SubplaylistMembership,
} from "@/lib/player/subplaylists";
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
  anilistNextRedundant,
  anilistNextEpisode,
  onEdit,
  onFixMatch,
  markWatchedEpisode,
  onMarkWatched,
  onScore,
  onRemove,
  onResetSwipe,
  onAddPath,
  addsAtEnd,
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
  playbackFirst,
  onQueue,
  onPlayNext,
  onPlayNow,
  moveTargets,
  onSendTo,
  onRemoveEverywhere,
  anchor,
  onClose,
}: {
  title: string;
  anilistSource: string;
  imdbQuery: string;
  anilistMediaId?: number | null;
  anilistUsername?: string;
  afterEpisode?: number | null;
  anilistNextRedundant: boolean;
  anilistNextEpisode: number | null;
  onEdit: () => void;
  onFixMatch?: () => void;
  markWatchedEpisode?: number;
  onMarkWatched?: () => void;
  onScore?: () => void;
  onRemove: () => void;
  onResetSwipe: () => void;
  onAddPath?: (path: string) => PathAdd;
  addsAtEnd: boolean;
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
  playbackFirst: boolean;
  onQueue?: () => void;
  onPlayNext?: () => void;
  onPlayNow?: () => void;
  moveTargets?: readonly { id: string; name: string }[];
  onSendTo?: (to: string, copy: boolean) => void;
  onRemoveEverywhere?: () => void;
  anchor?: MenuAnchor;
  onClose?: () => void;
}) {
  return (
    <MediaLinksMenu
      label={title}
      anilistSource={anilistSource}
      imdbQuery={imdbQuery}
      anilistMediaId={anilistMediaId}
      anilistUsername={anilistUsername}
      afterEpisode={afterEpisode}
      anilistNextRedundant={anilistNextRedundant}
      anilistNextEpisode={anilistNextEpisode}
      onAddPath={onAddPath}
      addsAtEnd={addsAtEnd}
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
      // The trigger spans the row's height, so the menu opens right at the row's edge.
      menuSideOffset={0}
      // The trigger fills its cell, which clips an outer outline: the focus ring is inset.
      triggerClassName="flex h-full w-full items-center justify-center border-l border-border text-muted-foreground hover:bg-secondary hover:text-foreground data-[state=open]:bg-foreground data-[state=open]:text-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/70"
      missingLocal={missingLocal}
      sftpConfigured={sftpConfigured}
      partialLocal={partialLocal}
      sourceName={sourceName}
      onDownload={onDownload}
      untrustedDomain={untrustedDomain}
      onTrustDomain={onTrustDomain}
      playbackFirst={playbackFirst}
      onQueue={onQueue}
      onPlayNext={onPlayNext}
      onPlayNow={onPlayNow}
      moveTargets={moveTargets}
      onSendTo={onSendTo}
      onRemoveEverywhere={onRemoveEverywhere}
      anchor={anchor}
      onClose={onClose}
    />
  );
});

/**
 * The AniList cover in the art column: cropped near the top, fading in from the left.
 * In a narrow list the fade starts later, since the title extends into the column's start.
 */
const COVER_CLASS =
  "self-stretch bg-cover filter-[opacity(50%)] bg-[position:center_25%] [mask-image:linear-gradient(to_right,transparent_40%,black_80%)] @lg:[mask-image:linear-gradient(to_right,transparent,black_40%)]";

function swipeIcon(
  action: Exclude<SwipeActionId, "none">,
  row: { queue: boolean; addsAtEnd: boolean },
): ComponentType<{ className?: string }> {
  switch (action) {
    case "playNext":
      return row.queue ? ListEnd : ListStart;
    case "toggleSelect":
      return Check;
    case "remove":
      return Trash2;
    case "playNow":
      return Play;
    case "openAnilist":
      return AnilistIcon;
    case "addNextEpisode":
      return row.addsAtEnd ? ListPlusEnd : ListPlus;
  }
}

/** Panel uncovered by the sliding row: on the left side for a right swipe, and vice versa. */
function SwipeReveal({
  action,
  side,
  offset,
  label,
  selected,
  queue,
  addsAtEnd,
}: {
  action: SwipeActionId;
  side: "left" | "right";
  offset: number;
  label: string;
  selected: boolean;
  queue: boolean;
  addsAtEnd: boolean;
}) {
  if (action === "none") return null;
  const Icon = swipeIcon(action, { queue, addsAtEnd });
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
  "shrink-0 self-center rounded-[3px] border-[1.5px] px-1.5 text-[10px] font-semibold uppercase leading-4 tracking-wide";

const TITLE_STATE_CLASS: Record<Exclude<RowTitleState, null>, string> = {
  missing: "text-al-red",
  network: "text-purple-400",
  played: "text-muted-foreground font-medium",
};

/** Height and columns of a row's sliding sheet: bar, grip, body (title and art), menu. */
function sheetLayout(marker: ReturnType<typeof parsePlaylistMarker>) {
  if (!marker) {
    return "h-[52px] grid-cols-[5px_34px_minmax(0,1fr)_7rem_2rem] @lg:grid-cols-[5px_34px_minmax(0,1fr)_148px_32px]";
  }
  return cn(
    "grid-cols-[5px_34px_minmax(0,1fr)_2rem]",
    marker.kind === "section" ? "h-10" : "h-[26px]",
  );
}

/** The current row's grip: a "playing" glyph, still while paused. */
function PlayingGlyph({ playing }: { playing: boolean }) {
  return (
    <span aria-hidden className="flex items-end gap-0.5">
      {[0, 1, 2].map((n) => (
        // An empty string, not a boolean: `data-paused="false"` would still match the selector.
        <span key={n} className="eq-bar" data-paused={playing ? undefined : ""} />
      ))}
    </span>
  );
}

export const PlaylistRow = memo(function PlaylistRow({
  item,
  index,
  active,
  playing,
  played = false,
  queued = false,
  subplaylists,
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
  anilistNextRedundant = false,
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
  addsAtEnd = false,
  onAddMarker,
  inSection = false,
  hidden = false,
  collapsed = false,
  sectionSize = 0,
  onToggleSection,
  inSubplaylist,
  onPlayNext,
  onPullNext,
  onPlayNow,
  moveTargets,
  onSendTo,
  onRemoveEverywhere,
  onSelectionMenu,
}: {
  item: MediaItem;
  index: number;
  active: boolean;
  playing: boolean;
  /** Row lies above the current row. */
  played?: boolean;
  /** Sub-playlist row whose entry waits in the room's playlist: greyed out, marked "in room". */
  queued?: boolean;
  /** Main playlist row: the sub-playlists that also hold its entry, in tab order. */
  subplaylists?: readonly SubplaylistMembership[];
  selecting: boolean;
  selected: boolean;
  onPlay: (index: number, point: ClientPoint) => void;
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
  /** `onPlayNext` queues this row: "Queue" instead of "Next". */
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
  /** The episode after the AniList progress is this row's or the one after it. */
  anilistNextRedundant?: boolean;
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
  /** `onAddAfterRow` adds at the end of the list instead of below this row. */
  addsAtEnd?: boolean;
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
  /** Playing the row copies its entry into the room's playlist, and a double-click asks how. */
  inSubplaylist: boolean;
  /** Menu entry that plays the row next, or queues it with `queueAction`. */
  onPlayNext: (id: string) => void;
  /** Sub-playlist rows: menu entry that plays the row next instead of queueing it. */
  onPullNext: (id: string) => void;
  /** Menu entry that plays the row now; sub-playlist rows offer `onPullNext` in its place. */
  onPlayNow: (id: string) => void;
  /** Sub-playlists the row can be moved or copied to; empty hides "Move to ..." and "Copy to ...". */
  moveTargets?: readonly { id: string; name: string }[];
  onSendTo?: (id: string, to: string, copy: boolean) => void;
  /** Main playlist rows: "Remove everywhere", offered when a sub-playlist also holds the entry. */
  onRemoveEverywhere?: (id: string) => void;
  /** Open the menu of the selection, for a right-click on one of its rows. */
  onSelectionMenu?: (anchor: MenuAnchor) => void;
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
  const handlePlayNext = useCallback(() => onPlayNext(item.id), [onPlayNext, item.id]);
  const handlePullNext = useCallback(() => onPullNext(item.id), [onPullNext, item.id]);
  const handlePlayNow = useCallback(() => onPlayNow(item.id), [onPlayNow, item.id]);
  const handleSendTo = useCallback(
    (to: string, copy: boolean) => onSendTo?.(item.id, to, copy),
    [onSendTo, item.id],
  );
  const handleRemoveEverywhere = useCallback(
    () => onRemoveEverywhere?.(item.id),
    [onRemoveEverywhere, item.id],
  );
  const marker = parsePlaylistMarker(item.source);
  const offersPlayback = !marker && !active;
  const menuPlayNext = inSubplaylist ? handlePullNext : queueAction ? undefined : handlePlayNext;
  // A section moves or copies with its rows; the played section stays where it is.
  const transferable =
    !marker || (marker.kind === "section" && marker.name !== PLAYED_SECTION);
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
    onPlay: (point) => onPlay(index, point),
    onToggleSelect: () => onToggleSelect(item.id),
    onShiftSelect: () => onShiftSelect(item.id),
    onSwipeLeft: () => onSwipeAction(leftAction, item.id),
    onSwipeRight: () => onSwipeAction(rightAction, item.id),
  });

  /** Where the row was right-clicked, while its menu is open there. */
  const [menuAnchor, setMenuAnchor] = useState<MenuAnchor | null>(null);
  const closeContextMenu = useCallback(() => setMenuAnchor(null), []);
  const lastPointerType = useRef("");
  const openContextMenu = (event: ReactMouseEvent<HTMLLIElement>) => {
    // From inside an open menu, whose React parent is the row: its links keep the browser's menu.
    if (!event.currentTarget.contains(event.target as Node)) return;
    // A long press also fires this on some touch devices, but has its own gestures.
    if (lastPointerType.current === "touch") return;
    event.preventDefault();
    // Ctrl+click on macOS has started a tap.
    handlers.onPointerCancel();
    const anchor = { row: event.currentTarget, point: { x: event.clientX, y: event.clientY } };
    if (selecting && selected) onSelectionMenu?.(anchor);
    else setMenuAnchor(anchor);
  };

  const sheetStyle: CSSProperties = {
    transform: offset ? `translate3d(${offset}px, 0, 0)` : undefined,
    transition: animating ? "transform 160ms ease" : undefined,
  };

  const host = urlHost(item.source);
  // `RowText` shows the host itself, which the subtitle of a URL holds as well.
  const details = item.videoLink ? item.channel : item.subtitle || item.artist;
  const meta = details && details !== host ? details : "";
  const dur = item.duration > 0 ? formatTime(item.duration) : "";
  const sub = [meta, dur].filter(Boolean).join(" · ");
  const listBadges = subplaylistBadges(subplaylists ?? []);
  const hasBadges = missingLocal || showPartial || queued || untrusted || listBadges.length > 0;
  const titleState = rowTitleState({
    missing: missingLocal,
    network: isNetworkMediaPath(item.source) && !item.videoLink,
    played,
  });

  /** The row's menu behind its button or, with `at`, open at that point. */
  const rowMenu = (at?: MenuAnchor) => (
    <RowMenu
      key={`rm-${item.id}-${missingLocal ? "miss" : partialLocal ? "partial" : "ok"}`}
      title={item.title}
      anilistSource={item.source}
      imdbQuery={seriesTitleForAnilist(item)}
      anilistMediaId={anilistMediaId}
      afterEpisode={episodeNumberFromLabel(item.episodeLabel)}
      anilistNextRedundant={anilistNextRedundant}
      anilistNextEpisode={anilistNextEpisode}
      onEdit={handleEdit}
      onFixMatch={marker || !canMatch(item) ? undefined : handleFixMatch}
      markWatchedEpisode={markWatchedEpisode}
      onMarkWatched={marker || markWatchedEpisode == null ? undefined : handleMarkWatched}
      onScore={marker || scoreMediaId == null ? undefined : handleScore}
      onRemove={handleRemove}
      onResetSwipe={resetSwipe}
      anilistUsername={anilistUsername}
      onAddPath={onAddAfterRow ? handleAddPath : undefined}
      addsAtEnd={addsAtEnd}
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
      playbackFirst={rowMenuStartsWithPlayback({ left: swipeLeft, right: swipeRight })}
      onQueue={offersPlayback && queueAction ? handlePlayNext : undefined}
      onPlayNext={offersPlayback ? menuPlayNext : undefined}
      onPlayNow={offersPlayback && !inSubplaylist ? handlePlayNow : undefined}
      moveTargets={transferable ? moveTargets : undefined}
      onSendTo={onSendTo && transferable ? handleSendTo : undefined}
      onRemoveEverywhere={
        onRemoveEverywhere && subplaylists?.length ? handleRemoveEverywhere : undefined
      }
      anchor={at}
      onClose={at ? closeContextMenu : undefined}
    />
  );

  return (
    <li
      data-playlist-index={index}
      aria-current={active ? "true" : undefined}
      className={cn(
        "group relative overflow-hidden border-b border-border bg-background select-none",
        inSection && "ml-7",
        hidden && "hidden",
        selecting && selected && "ring-1 ring-inset ring-playing/50",
      )}
      onPointerDownCapture={(e) => {
        lastPointerType.current = e.pointerType;
      }}
      onContextMenu={openContextMenu}
    >
      <SwipeReveal
        action={rightAction}
        side="left"
        offset={offset}
        label={rightLabel}
        selected={selected}
        queue={queueAction}
        addsAtEnd={addsAtEnd}
      />
      <SwipeReveal
        action={leftAction}
        side="right"
        offset={offset}
        label={leftLabel}
        selected={selected}
        queue={queueAction}
        addsAtEnd={addsAtEnd}
      />

      <div
        style={sheetStyle}
        className={cn(
          "relative z-10 grid items-center overflow-hidden",
          sheetLayout(marker),
          selecting && selected
            ? "bg-playing/10"
            : active
              ? "bg-current-row"
              : marker
                ? "bg-background"
                : "bg-card",
        )}
      >
        <span
          className={cn(
            "self-stretch",
            !marker && anilistTitleToneClass && ANILIST_TONE_BAR_CLASS[anilistTitleToneClass],
          )}
          title={marker ? undefined : anilistTitleTooltip}
        />
        <button
          type="button"
          className={cn(
            "inline-flex w-[34px] touch-none items-center justify-center rounded-lg text-muted-foreground active:bg-secondary/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/70",
            marker && marker.kind !== "section" ? "h-[26px]" : "h-10",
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
          {active && !marker ? (
            <PlayingGlyph playing={playing} />
          ) : (
            <GripVertical className={marker ? "size-4" : "size-5"} />
          )}
        </button>

        <div
          className={cn(
            "min-w-0 touch-pan-y select-none items-center self-stretch",
            // Title and art share the gesture area, so gestures also start on the art.
            marker ? "flex" : "col-span-2 grid grid-cols-subgrid",
            queued && "opacity-50",
          )}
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
                    inSubplaylist
                      ? "Double-click for Queue, Play next or Play now"
                      : "Double-click to play",
                    ...swipeHints,
                    "Long-press to copy title",
                    "Shift+click to multi-select",
                    "Right-click for the menu",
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
            <RowText
              className={cn(
                "relative z-10 pr-2",
                // Without a cover the text takes its column, with one its transparent start.
                anilistCoverUrl ? "-mr-11 @lg:mr-0" : "col-span-2",
              )}
              title={displayTitle}
              titleClassName={cn(
                titleState ? TITLE_STATE_CLASS[titleState] : "text-foreground",
                titleState !== "played" && "font-bold",
              )}
              titleTooltip={[
                displayTitle,
                displayTitle === item.title ? "" : item.title,
                anilistTitleTooltip,
              ]
                .filter(Boolean)
                .join("\n")}
              episode={
                item.episodeLabel ? (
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
                ) : null
              }
              badges={
                hasBadges ? (
                  <>
                    {missingLocal ? (
                      <span
                        className={cn(
                          LOCAL_FILE_BADGE_CLASS,
                          "border-al-red bg-card text-al-red",
                        )}
                        title="Not found under media directories; playing it opens the download picker"
                      >
                        missing
                      </span>
                    ) : showPartial ? (
                      <span
                        className={cn(
                          LOCAL_FILE_BADGE_CLASS,
                          "border-warn bg-card text-warn",
                        )}
                        title="Partially downloaded; playing it resumes the download"
                      >
                        partial
                      </span>
                    ) : null}
                    {queued ? (
                      <span
                        className={cn(
                          LOCAL_FILE_BADGE_CLASS,
                          "border-muted-foreground/60 bg-card text-muted-foreground",
                        )}
                        title="In the room's playlist, at or after its current item"
                      >
                        in room
                      </span>
                    ) : null}
                    {listBadges.map((badge) => (
                      <span
                        key={badge.played ? "played" : "unplayed"}
                        className={cn(
                          LOCAL_FILE_BADGE_CLASS,
                          "min-w-0 max-w-32 shrink truncate normal-case",
                          "border-muted-foreground/60 bg-card text-muted-foreground",
                          badge.played && "border-dashed opacity-60",
                        )}
                        title={badge.title}
                      >
                        {badge.label}
                      </span>
                    ))}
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
                  </>
                ) : null
              }
              host={host}
              subtitle={sub}
              subtitleTooltip={item.source}
            />
          )}
          {marker || !anilistCoverUrl ? null : (
            <span
              aria-hidden
              className={cn(COVER_CLASS, missingLocal && "opacity-45")}
              style={{ backgroundImage: `url(${anilistCoverUrl})` }}
            />
          )}
        </div>

        {!selecting ? (
          rowMenu()
        ) : (
          <span aria-hidden />
        )}
      </div>
      {menuAnchor ? rowMenu(menuAnchor) : null}
    </li>
  );
});
