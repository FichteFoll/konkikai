import {
  memo,
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { Check, ChevronDown, GripVertical, ListPlus } from "lucide-react";
import {
  isQueueAboveSeparatorAction,
  isQueueAboveSeparatorActionMany,
  usePlayerStore,
} from "@/lib/player/store";
import { toast } from "sonner";
import { MediaLinksMenu } from "@/components/player/media-links-menu";
import { MarkerDialog } from "@/components/player/marker-dialog";
import { ConfirmDialog } from "@/components/player/confirm-dialog";
import { cn } from "@/lib/utils";
import { copyToClipboard, vibrate } from "@/lib/player/feedback";
import { formatTime, isNetworkMediaPath, isResolvableVideoUrl } from "@/lib/player/format";
import type { MediaItem } from "@/lib/player/types";
import {
  formatPlaylistMarker,
  markerInsertIndex,
  parsePlaylistMarker,
  playlistSections,
  sectionEnds as findSectionEnds,
  type PlaylistMarker,
} from "@/lib/player/playlist-markers";
import { seriesTitleForAnilist } from "@/lib/player/use-anilist-sync";
import { useAnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import { useCollapsedSections } from "@/components/player/playlist/use-collapsed-sections";
import { useMissingLocalSources } from "@/components/player/playlist/use-missing-local-sources";
import {
  usePlaylistSelection,
  type PlaylistSelectionChange,
} from "@/components/player/playlist/use-playlist-selection";
import { usePlaylistDrag } from "@/components/player/playlist/use-playlist-drag";
import { DragGhost } from "@/components/player/playlist/drag-ghost";
import {
  anilistEpisodeTone,
  anilistTitleTone,
  episodeNumberFromLabel,
  episodeOrderWarningIds,
  episodePositionsByMedia,
  type AnilistListTone,
  type EpisodePosition,
} from "@/lib/player/anilist-tones";

const ANILIST_TONE_CLASS: Record<Exclude<AnilistListTone, null>, string> = {
  red: "text-rose-400 dark:text-rose-300",  // AniList not-on-list (not the same as missing-local)
  // Gap / order warnings (formerly orange) — yellow for clearer contrast vs blue
  orange: "text-yellow-500 dark:text-yellow-300",
  green: "text-emerald-600 dark:text-emerald-400",
  // Already watched / paused / planning (formerly yellow) → blue
  yellow: "text-blue-600 dark:text-blue-400",
};

const SWIPE_THRESHOLD = 72;
/** Hold row body this long (without moving): copy title, or range-select when multi-selecting. */
const COPY_LONG_PRESS_MS = 480;

const RowMenu = memo(function RowMenu({
  title,
  anilistQuery,
  anilistUsername,
  afterEpisode,
  onEdit,
  onRemove,
  onResetSwipe,
  onAddPath,
  onAddMarker,
  isMarker,
  isSection,
  missingLocal,
  sourceName,
}: {
  title: string;
  anilistQuery: string;
  anilistUsername?: string;
  afterEpisode?: number | null;
  onEdit: () => void;
  onRemove: () => void;
  onResetSwipe: () => void;
  onAddPath?: (path: string) => boolean;
  onAddMarker: () => void;
  isMarker: boolean;
  isSection: boolean;
  missingLocal: boolean;
  sourceName: string;
}) {
  return (
    <MediaLinksMenu
      label={title}
      anilistQuery={anilistQuery}
      anilistUsername={anilistUsername}
      afterEpisode={afterEpisode}
      onAddPath={onAddPath}
      onAddMarker={onAddMarker}
      onEdit={onEdit}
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
      sourceName={sourceName}
    />
  );
});

const PlaylistRow = memo(function PlaylistRow({
  item,
  index,
  active,
  playing,
  selecting,
  selected,
  onPlay,
  onRemove,
  onEdit,
  onPlayNext,
  onMoveToEnd,
  onGripPointerDown,
  onToggleSelect,
  onShiftSelect,
  onExitSelect,
  onSwipePlayNext,
  onSwipeToggleSelect,
  /** When set, this row follows a shared multi-select swipe offset (left only). */
  sharedSwipeOffset,
  sharedSwiping,
  onSharedSwipeOffset,
  /** Left-swipe reveal label: "Next" (play next) or "Queue" (above separator). */
  leftActionLabel = "Next",
  anilistUsername = "",
  anilistCoverUrl = null,
  anilistTitleToneClass = null as AnilistListTone,
  anilistEpisodeToneClass = null as AnilistListTone,
  episodeOrderWarning = false,
  missingLocal = false,
  onAddPath,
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
  onPlayNext: (id: string) => void;
  onMoveToEnd: (id: string) => void;
  onGripPointerDown: (index: number, event: ReactPointerEvent<HTMLButtonElement>) => void;
  onToggleSelect: (id: string) => void;
  /** Shift+click — enter multi-select or extend a range. */
  onShiftSelect: (id: string) => void;
  /** Exit multi-select (Clear button / empty selection). */
  onExitSelect: () => void;
  /** Left swipe: Next (whole selection when multi-selected). */
  onSwipePlayNext: () => void;
  /** Right swipe: select/deselect this row only. */
  onSwipeToggleSelect: () => void;
  sharedSwipeOffset?: number;
  sharedSwiping?: boolean;
  onSharedSwipeOffset?: (offset: number, swiping: boolean) => void;
  leftActionLabel?: string;
  anilistUsername?: string;
  anilistCoverUrl?: string | null;
  anilistTitleToneClass?: AnilistListTone;
  anilistEpisodeToneClass?: AnilistListTone;
  /** Same-show episode appears out of order relative to others in the playlist. */
  episodeOrderWarning?: boolean;
  /** True when basename is not under mediaSearchDirectories (local only). */
  missingLocal?: boolean;
  onAddPath?: (path: string) => boolean;
  /** Open the add-marker dialog for the slot below `index`. */
  onAddMarker: (index: number) => void;
  /** Row sits inside a named playlist section. */
  inSection?: boolean;
  /** Row belongs to a collapsed section. */
  hidden?: boolean;
  /** Section marker rows: whether their section is collapsed. */
  collapsed?: boolean;
  /** Section marker rows: number of rows in their section. */
  sectionSize?: number;
  onToggleSection?: (index: number) => void;
}) {
  const [offsetX, setOffsetX] = useState(0);
  const [swiping, setSwiping] = useState(false);
  const startRef = useRef<{ x: number; y: number; active: boolean } | null>(null);
  const axisRef = useRef<"h" | "v" | null>(null);
  const lastOffsetRef = useRef(0);
  /** Double-tap detection for play (single tap is intentionally a no-op). */
  const lastTapRef = useRef<{ id: string; t: number } | null>(null);
  /** Long-press on row body → copy title, or range-select when already multi-selecting. */
  const copyTimerRef = useRef<number | null>(null);
  const copyFiredRef = useRef(false);
  /** Left-swipe on a selected row drives every selected row (Next). Right is always solo. */
  const bulkLeftSwipe = selecting && selected && onSharedSwipeOffset != null;

  const resetSwipe = useCallback(() => {
    setOffsetX(0);
    setSwiping(false);
    startRef.current = null;
    axisRef.current = null;
    lastOffsetRef.current = 0;
    if (bulkLeftSwipe) onSharedSwipeOffset?.(0, false);
  }, [bulkLeftSwipe, onSharedSwipeOffset]);

  const clearCopyTimer = useCallback(() => {
    if (copyTimerRef.current != null) {
      window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = null;
    }
  }, []);

  const copyLabel = [item.title, item.episodeLabel].filter(Boolean).join(" · ");

  const handleEdit = useCallback(() => onEdit(item), [onEdit, item]);
  const handleRemove = useCallback(() => onRemove(item.id), [onRemove, item.id]);
  const handleAddMarker = useCallback(() => onAddMarker(index), [onAddMarker, index]);
  const marker = parsePlaylistMarker(item.source);
  const handleToggleSection = useCallback(
    () => onToggleSection?.(index),
    [onToggleSection, index],
  );

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const target = event.target as HTMLElement;
    if (
      target.closest("button") ||
      target.closest("[role='menu']") ||
      target.closest("[role='menuitem']") ||
      target.closest("[data-radix-collection-item]")
    ) {
      return;
    }
    startRef.current = { x: event.clientX, y: event.clientY, active: true };
    axisRef.current = null;
    copyFiredRef.current = false;
    clearCopyTimer();
    // Long-press: in multi-select → range-select from anchor; otherwise copy title.
    // Movement / swipe cancels.
    copyTimerRef.current = window.setTimeout(() => {
      copyTimerRef.current = null;
      copyFiredRef.current = true;
      lastTapRef.current = null;
      if (selecting) {
        onShiftSelect(item.id);
        vibrate(12);
        return;
      }
      const text = copyLabel.trim();
      if (!text) return;
      void copyToClipboard(text);
    }, COPY_LONG_PRESS_MS);
  };

  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const start = startRef.current;
    if (!start?.active) return;
    const dx = event.clientX - start.x;
    const dy = event.clientY - start.y;

    if (!axisRef.current) {
      if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
      clearCopyTimer();
      axisRef.current = Math.abs(dx) > Math.abs(dy) ? "h" : "v";
      if (axisRef.current === "v") {
        startRef.current = null;
        return;
      }
      setSwiping(true);
      try {
        event.currentTarget.setPointerCapture(event.pointerId);
      } catch {
        /* ignore */
      }
    }

    if (axisRef.current !== "h") return;
    event.preventDefault();
    const next = Math.max(-140, Math.min(140, dx));
    lastOffsetRef.current = next;
    // Local update = this row's sheet + reveals move immediately.
    // Shared offset only for left swipe on a multi-selected group (Next).
    setOffsetX(next);
    if (bulkLeftSwipe) {
      if (next < 0) onSharedSwipeOffset!(next, true);
      else onSharedSwipeOffset!(0, false);
    }
  };

  const onPointerUp = (event: ReactPointerEvent<HTMLDivElement>) => {
    clearCopyTimer();
    const start = startRef.current;
    if (!start?.active) {
      resetSwipe();
      return;
    }

    // Long-press already handled (copy / range-select) — do not play / toggle from this up.
    if (copyFiredRef.current) {
      copyFiredRef.current = false;
      try {
        if (event.currentTarget.hasPointerCapture(event.pointerId)) {
          event.currentTarget.releasePointerCapture(event.pointerId);
        }
      } catch {
        /* ignore */
      }
      resetSwipe();
      return;
    }

    const target = event.target as HTMLElement;
    const fromChrome = Boolean(
      target.closest("button") ||
        target.closest("[role='menu']") ||
        target.closest("[role='menuitem']") ||
        target.closest("[data-radix-collection-item]"),
    );

    if (!fromChrome && axisRef.current === "h") {
      const finalOffset = lastOffsetRef.current;
      if (finalOffset <= -SWIPE_THRESHOLD) {
        onSwipePlayNext();
        vibrate(12);
      } else if (finalOffset >= SWIPE_THRESHOLD) {
        onSwipeToggleSelect();
        vibrate(12);
      }
      lastTapRef.current = null;
    } else if (
      !fromChrome &&
      axisRef.current === null &&
      Math.abs(event.clientX - start.x) < 6 &&
      Math.abs(event.clientY - start.y) < 6
    ) {
      // Multi-select: row body tap toggles that row (Clear button exits mode).
      // Shift+click still starts or extends a range (desktop).
      if (event.shiftKey) {
        onShiftSelect(item.id);
        lastTapRef.current = null;
      } else if (selecting) {
        onToggleSelect(item.id);
        lastTapRef.current = null;
      } else {
        // Single tap does not switch video — require double-tap / double-click.
        const now = Date.now();
        const prev = lastTapRef.current;
        if (prev && prev.id === item.id && now - prev.t < 380) {
          lastTapRef.current = null;
          if (!marker) onPlay(index);
        } else {
          lastTapRef.current = { id: item.id, t: now };
        }
      }
    }

    try {
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
    } catch {
      /* ignore */
    }
    resetSwipe();
  };

  const onDoubleClick = (event: React.MouseEvent<HTMLDivElement>) => {
    if (selecting) {
      onToggleSelect(item.id);
      return;
    }
    if (event.shiftKey) return;
    const target = event.target as HTMLElement;
    if (
      target.closest("button") ||
      target.closest("[role='menu']") ||
      target.closest("[role='menuitem']") ||
      target.closest("[data-radix-collection-item]")
    ) {
      return;
    }
    lastTapRef.current = null;
    if (!marker) onPlay(index);
  };

  // Active swiper: local offsetX. Other selected rows follow shared offset only for left (Next).
  const sharedLeft =
    selecting && selected && !swiping && (sharedSwipeOffset ?? 0) < 0
      ? (sharedSwipeOffset ?? 0)
      : 0;
  const displayOffset = sharedLeft !== 0 ? sharedLeft : offsetX;
  const displaySwiping = swiping || !!(selecting && selected && sharedSwiping && sharedLeft !== 0);

  const sheetStyle: CSSProperties = {
    transform: displayOffset ? `translate3d(${displayOffset}px, 0, 0)` : undefined,
    transition: displaySwiping ? undefined : "transform 160ms ease",
  };

  const showPlayNext = displayOffset < -24;
  const showToggleSelect = displayOffset > 24;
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
      <div
        className={cn(
          "pointer-events-none absolute inset-y-0 left-0 z-0 flex w-16 flex-col items-center justify-center gap-0.5",
          selected ? "bg-muted text-muted-foreground" : "bg-playing/40 text-playing",
        )}
        aria-hidden
        style={{
          opacity: showToggleSelect
            ? Math.min(1, Math.abs(displayOffset) / SWIPE_THRESHOLD)
            : 0,
        }}
      >
        <Check className="size-4" />
        <span className="text-[9px] font-semibold tracking-wide uppercase">
          {selected ? "Unpick" : "Select"}
        </span>
      </div>
      <div
        className="pointer-events-none absolute inset-y-0 right-0 z-0 flex w-16 flex-col items-center justify-center gap-0.5 bg-playing/40 text-playing"
        aria-hidden
        style={{
          opacity: showPlayNext
            ? Math.min(1, Math.abs(displayOffset) / SWIPE_THRESHOLD)
            : 0,
        }}
      >
        <ListPlus className="size-4" />
        <span className="text-[9px] font-semibold tracking-wide uppercase">{leftActionLabel}</span>
      </div>

      <div
        style={sheetStyle}
        className={cn(
          "relative z-10 flex items-center gap-1 overflow-hidden pr-1",
          inSection ? "pl-4" : "pl-1",
          marker ? "py-0.5" : "py-1.5",
          selecting && selected
            ? "bg-playing/10"
            : active
              ? "bg-secondary"
              : "bg-background",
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
                WebkitMaskImage:
                  "linear-gradient(to left, black 55%, transparent 100%)",
                maskImage:
                  "linear-gradient(to left, black 55%, transparent 100%)",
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
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={() => {
            clearCopyTimer();
            resetSwipe();
          }}
          onDoubleClick={onDoubleClick}
          title={
            marker
              ? item.source
              : selecting
                ? `Tap row to toggle · Long-press for range select · Swipe left for ${leftActionLabel} · Clear exits multi-select`
                : `Double-click to play · Swipe right to select · Swipe left for ${leftActionLabel} · Long-press to copy title · Shift+click to multi-select`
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
                    // Priority: missing local (red) > network purple > anilist > default
                    missingLocal
                      ? "text-red-500 underline decoration-red-500/60 decoration-2 underline-offset-2 dark:text-red-400"
                      : isNetworkMediaPath(item.source) &&
                          !isResolvableVideoUrl(item.source)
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
                      : item.title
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
                    title={
                      episodeOrderWarning
                        ? "Episode order for this show looks wrong in the playlist"
                        : undefined
                    }
                  >
                    {item.episodeLabel}
                    {episodeOrderWarning ? (
                      <span className="ml-0.5 font-sans" aria-label="out of order">
                        ⚠️
                      </span>
                    ) : null}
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
              key={`rm-${item.id}-${missingLocal ? "miss" : "ok"}`}
              title={item.title}
              anilistQuery={seriesTitleForAnilist(item)}
              afterEpisode={episodeNumberFromLabel(item.episodeLabel)}
              onEdit={handleEdit}
              onRemove={handleRemove}
              onResetSwipe={resetSwipe}
              anilistUsername={anilistUsername}
              onAddPath={onAddPath}
              onAddMarker={handleAddMarker}
              isMarker={marker != null}
              isSection={marker?.kind === "section"}
              missingLocal={missingLocal}
              sourceName={item.source}
            />
          ) : null}
        </div>
      </div>
    </li>
  );
});

/**
 * Marker row body: a rule, labelled with a collapse toggle for section starts.
 * Section ends look like plain separators, since every marker closes a section.
 */
function MarkerLine({
  marker,
  collapsed,
  sectionSize,
  onToggle,
}: {
  marker: PlaylistMarker;
  collapsed: boolean;
  sectionSize: number;
  onToggle: () => void;
}) {
  if (marker.kind !== "section") {
    return (
      <div className="flex min-w-0 flex-1 items-center">
        <span className="h-px flex-1 bg-border" />
      </div>
    );
  }
  return (
    <div className="flex min-w-0 flex-1 items-center gap-2">
      <button
        type="button"
        className="flex min-w-0 items-center gap-1 rounded-md py-0.5 pr-1.5 text-playing hover:bg-secondary"
        aria-expanded={!collapsed}
        onClick={onToggle}
      >
        <ChevronDown
          className={cn("size-4 shrink-0 transition-transform", collapsed && "-rotate-90")}
        />
        <span className="min-w-0 truncate text-xs font-semibold tracking-widest uppercase">
          {marker.name}
        </span>
        <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
          {sectionSize}
        </span>
      </button>
      <span className="h-px flex-1 bg-playing/60" />
    </div>
  );
}

/**
 * Closing marker of a section: a small tick ending the section's accent bar
 * instead of a full row. It stays a list row, so drops above it land at the
 * end of an expanded section; it is removed together with the section start.
 */
function SectionEndRow({
  index,
  title,
  hidden,
}: {
  index: number;
  title: string;
  /** The section is collapsed. */
  hidden: boolean;
}) {
  return (
    <li
      data-playlist-index={index}
      className={cn("relative h-2 select-none", hidden && "hidden")}
      title={title}
    >
      <span
        aria-hidden
        className="absolute top-0 left-1.5 h-1.5 w-3 rounded-bl border-b-2 border-l-2 border-playing/50"
      />
    </li>
  );
}

function EditPathDialog({
  item,
  onSave,
  onClose,
}: {
  item: MediaItem;
  onSave: (next: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState(item.source);
  useEffect(() => {
    setValue(item.source);
  }, [item]);

  return (
    // z-[70]: above fixed transport (z-50) and settings sheet (z-60)
    <div className="fixed inset-0 z-[70] flex items-end justify-center sm:items-center">
      <button
        type="button"
        className="absolute inset-0 bg-black/50"
        aria-label="Close"
        onClick={onClose}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="edit-path-title"
        // Mobile: sit above the transport bar (~5.75rem) + home indicator
        className="relative z-10 w-full max-w-lg rounded-t-2xl border border-border bg-background p-4 pb-[calc(1rem+env(safe-area-inset-bottom,0px))] shadow-xl max-sm:mb-[5.75rem] sm:mb-0 sm:rounded-2xl sm:pb-4"
      >
        <h2 id="edit-path-title" className="text-lg font-semibold tracking-tight">
          Edit playlist entry
        </h2>
        <p className="mt-1 text-xs text-muted-foreground">
          Original Syncplay line (filename or URL). Display title is derived from this.
        </p>
        <textarea
          value={value}
          onChange={(e) => setValue(e.target.value)}
          rows={3}
          className="mt-3 max-h-[40dvh] w-full resize-y break-all rounded-xl border border-border bg-secondary/40 px-3 py-2 font-mono text-sm outline-none focus:ring-2 focus:ring-playing/40"
          autoFocus
        />
        <div className="mt-4 flex justify-end gap-2">
          <button
            type="button"
            className="rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary"
            onClick={onClose}
          >
            Cancel
          </button>
          <button
            type="button"
            className="rounded-lg bg-foreground px-3 py-2 text-sm font-medium text-background"
            onClick={() => {
              onSave(value);
              onClose();
            }}
          >
            Save
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * The Syncplay playlist with sections, multi-select, swipe actions,
 * pointer reordering and AniList color hints.
 */
export const Playlist = memo(function Playlist({
  items,
  currentId,
  playing,
  onPlay,
  onRemove,
  onPlayNext,
  onMoveToEnd,
  onPlayNextMany,
  onMoveToEndMany,
  onRemoveMany,
  onReorderMany,
  onUpdateItem,
  onSelectionChange,
  selectionClearEpoch = 0,
  anilistUsername = "",
  anilistLoggedIn = false,
  onAddPath,
}: {
  items: MediaItem[];
  currentId: string | null;
  playing: boolean;
  onPlay: (index: number) => void;
  onRemove: (id: string) => void;
  onPlayNext: (id: string) => void;
  onMoveToEnd: (id: string) => void;
  onPlayNextMany: (ids: string[]) => void;
  onMoveToEndMany: (ids: string[]) => void;
  onRemoveMany: (ids: string[]) => void;
  onReorderMany: (ids: string[], to: number) => void;
  onUpdateItem: (id: string, nextRaw: string) => void;
  onSelectionChange?: (state: PlaylistSelectionChange) => void;
  /** Increment to force-exit multi-select (e.g. after header Next/Delete). */
  selectionClearEpoch?: number;
  anilistUsername?: string;
  anilistLoggedIn?: boolean;
  onAddPath?: (path: string) => boolean;
}) {
  const [editing, setEditing] = useState<MediaItem | null>(null);
  /** Row index the new marker goes below, while the add-marker dialog is open. */
  const [markerAfter, setMarkerAfter] = useState<number | null>(null);
  const { collapsedSections, toggleSection, renameCollapsedSection } =
    useCollapsedSections(items);
  /** Non-empty section whose removal awaits a choice: with or without its rows. */
  const [sectionRemoval, setSectionRemoval] = useState<{
    id: string;
    name: string;
    memberIds: string[];
  } | null>(null);
  const removeRow = useCallback(
    (id: string) => {
      const index = items.findIndex((it) => it.id === id);
      const marker = parsePlaylistMarker(items[index]?.source ?? "");
      if (marker?.kind !== "section") {
        onRemove(id);
        return;
      }
      const sections = playlistSections(items.map((it) => it.source));
      const members = items.filter((_, i) => sections[i] === index).map((it) => it.id);
      if (members.length === 0) {
        onRemove(id);
        return;
      }
      setSectionRemoval({ id, name: marker.name, memberIds: members });
    },
    [items, onRemove],
  );
  const anilistInfo = useAnilistRowInfo(items, anilistLoggedIn);
  const selection = usePlaylistSelection(items, { onSelectionChange, selectionClearEpoch });
  const {
    selecting,
    selectedIds,
    enterSelect,
    exitSelect,
    toggleSelect,
    shiftSelect,
    bulkSwipeOffset,
    bulkSwiping,
    onSharedSwipeOffset,
  } = selection;

  const listRef = useRef<HTMLUListElement>(null);
  const isMissingLocal = useMissingLocalSources(items, currentId);
  const insertIntoPlaylist = usePlayerStore((s) => s.insertIntoPlaylist);
  const insertSection = usePlayerStore((s) => s.insertSection);
  const renameSection = usePlayerStore((s) => s.renameSection);
  const onFileDragOver = useCallback((e: React.DragEvent) => {
    if (![...e.dataTransfer.types].includes("Files")) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
  }, []);

  const onFileDrop = useCallback(
    (e: React.DragEvent) => {
      if (![...e.dataTransfer.types].includes("Files")) return;
      e.preventDefault();
      e.stopPropagation();
      const files = e.dataTransfer.files;
      if (!files?.length) return;
      const root = listRef.current;
      let insertAt = items.length;
      if (root) {
        const y = e.clientY;
        const rows = root.querySelectorAll<HTMLElement>("[data-playlist-index]");
        insertAt = rows.length;
        rows.forEach((el) => {
          const r = el.getBoundingClientRect();
          const mid = r.top + r.height / 2;
          if (y < mid) {
            const idx = Number(el.dataset.playlistIndex);
            if (Number.isFinite(idx) && idx < insertAt) insertAt = idx;
          }
        });
      }
      let at = insertAt;
      for (const f of Array.from(files)) {
        const name = f.name;
        if (!name) continue;
        const item = insertIntoPlaylist(at, name);
        if (item) at += 1;
      }
      if (at > insertAt) {
        toast.success(
          at - insertAt === 1
            ? `Added ${files[0]?.name}`
            : `Added ${at - insertAt} files`,
        );
      }
    },
    [items.length, insertIntoPlaylist],
  );


  /** Keep playlist scroll position stable across reorder / selection chrome changes. */
  const preserveScroll = useCallback((fn: () => void) => {
    const root =
      (listRef.current?.closest("[data-playlist-root]") as HTMLElement | null) ??
      (listRef.current?.closest(".overflow-y-auto") as HTMLElement | null);
    const top = root?.scrollTop ?? 0;
    fn();
    const restore = () => {
      if (root) root.scrollTop = top;
    };
    restore();
    requestAnimationFrame(() => {
      restore();
      requestAnimationFrame(restore);
    });
  }, []);
  const { overlayRef, onGripPointerDown } = usePlaylistDrag({
    items,
    listRef,
    selection,
    onReorderMany,
  });

  if (items.length === 0) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center rounded-2xl border border-dashed border-border px-6 py-16 text-center">
        <p className="text-sm font-medium">Playlist is empty</p>
        <p className="mt-1 text-xs text-muted-foreground">
          Add a path or URL to start a Syncplay queue.
        </p>
      </div>
    );
  }

  const orderWarningIds = episodeOrderWarningIds(items);
  const editingMarker = editing ? parsePlaylistMarker(editing.source) : null;
  const editingSection = editingMarker?.kind === "section" ? editingMarker : null;
  const lines = items.map((it) => it.source);
  const sections = playlistSections(lines);
  const sectionEnds = findSectionEnds(lines);
  const isCollapsed = (start: number | null | undefined) =>
    start != null && collapsedSections.has(lines[start]!);
  const sectionSizes = new Map<number, number>();
  for (const start of sections) {
    if (start != null) sectionSizes.set(start, (sectionSizes.get(start) ?? 0) + 1);
  }

  const epPositionsByMedia = anilistLoggedIn
    ? episodePositionsByMedia(items, anilistInfo)
    : new Map<number, EpisodePosition[]>();

  return (
    <>
      <ul
        ref={listRef}
        className="flex select-none flex-col gap-0.5 [overflow-anchor:none]"
        onDragOver={onFileDragOver}
        onDrop={onFileDrop}
      >
        {items.map((item, index) => {
          const info = anilistInfo[item.source];
          const currentIndex = items.findIndex((it) => it.id === currentId);
          const fileEp = episodeNumberFromLabel(item.episodeLabel);
          const epNum = info?.effectiveEpisode ?? fileEp;
          const aboveCurrent = currentIndex >= 0 && index < currentIndex;
          const isCurrent = item.id === currentId;
          const epTone =
            info && epNum != null && info.inList
              ? anilistEpisodeTone(epNum, info.progress ?? null, {
                  aboveCurrent,
                  isCurrent,
                  epPositions:
                    info.mediaId != null
                      ? epPositionsByMedia.get(info.mediaId) ?? null
                      : null,
                  thisIndex: index,
                  currentIndex,
                })
              : null;
          const titleTone =
            info != null
              ? anilistTitleTone(info.inList, info.status, info.matched)
              : null;
          if (sectionEnds.has(index)) {
            return (
              <SectionEndRow
                key={item.id}
                index={index}
                title={item.source}
                hidden={isCollapsed(sectionEnds.get(index))}
              />
            );
          }
          return (
          <PlaylistRow
            key={item.id}
            item={item}
            index={index}
            active={item.id === currentId}
            playing={playing}
            selecting={selecting}
            selected={selectedIds.has(item.id)}
            onPlay={onPlay}
            onRemove={removeRow}
            onEdit={setEditing}
            onPlayNext={onPlayNext}
            onMoveToEnd={onMoveToEnd}
            leftActionLabel={
              isQueueAboveSeparatorAction(
                index,
                items.map((it) => it.source),
              )
                ? "Queue"
                : "Next"
            }
            anilistUsername={anilistUsername}
            anilistCoverUrl={info?.coverImage ?? null}
            anilistTitleToneClass={anilistLoggedIn ? titleTone : null}
            anilistEpisodeToneClass={anilistLoggedIn ? epTone : null}
            episodeOrderWarning={orderWarningIds.has(item.id)}
            missingLocal={isMissingLocal(item.source)}
            onAddPath={onAddPath}
            onAddMarker={setMarkerAfter}
            inSection={sections[index] != null}
            // The playing row stays visible, so the current position is never hidden
            hidden={isCollapsed(sections[index]) && item.id !== currentId}
            collapsed={collapsedSections.has(item.source)}
            sectionSize={sectionSizes.get(index) ?? 0}
            onToggleSection={toggleSection}
            onGripPointerDown={onGripPointerDown}
            onToggleSelect={toggleSelect}
            onShiftSelect={shiftSelect}
            onExitSelect={exitSelect}
            sharedSwipeOffset={bulkSwipeOffset}
            sharedSwiping={bulkSwiping}
            onSharedSwipeOffset={onSharedSwipeOffset}
            onSwipePlayNext={() => {
              // play-next reorders rows; without this the scrollport jumps under the finger.
              preserveScroll(() => {
                if (selecting) {
                  const paths = items.map((it) => it.source);
                  const ids =
                    selectedIds.has(item.id) && selectedIds.size > 0
                      ? items.filter((i) => selectedIds.has(i.id)).map((i) => i.id)
                      : [item.id];
                  const indices = ids
                    .map((id) => items.findIndex((it) => it.id === id))
                    .filter((i) => i >= 0);
                  const queue = isQueueAboveSeparatorActionMany(indices, paths);
                  onPlayNextMany(ids);
                  if (ids.length > 1) {
                    toast(queue ? `Queued ${ids.length}` : `${ids.length} play next`);
                  } else {
                    toast(queue ? "Queued" : "Play next");
                  }
                  onSharedSwipeOffset(0, false);
                  exitSelect();
                } else {
                  onPlayNext(item.id);
                }
              });
            }}
            onSwipeToggleSelect={() => {
              // Solo row only — never the whole group.
              if (!selecting) {
                enterSelect(item.id);
              } else {
                toggleSelect(item.id);
              }
              onSharedSwipeOffset(0, false);
            }}
          />
          );
        })}
      </ul>

      <DragGhost ref={overlayRef} />

      {markerAfter != null ? (
        <MarkerDialog
          title="Add marker"
          description="Adds an empty section with this name, or a plain separator when left empty."
          allowSeparator
          onClose={() => setMarkerAfter(null)}
          onSave={(name) => {
            const lines = items.map((it) => it.source);
            const at = markerInsertIndex(lines, markerAfter);
            const added = name.trim()
              ? insertSection(name, [], at)
              : insertIntoPlaylist(at, formatPlaylistMarker("", lines));
            if (!added) toast.error("Could not add marker");
          }}
        />
      ) : null}

      {sectionRemoval ? (
        <ConfirmDialog
          title={`Remove section ${sectionRemoval.name}?`}
          message={
            sectionRemoval.memberIds.length === 1
              ? "It contains 1 playlist item, which is removed as well unless you keep it."
              : `It contains ${sectionRemoval.memberIds.length} playlist items, which are removed as well unless you keep them.`
          }
          confirmLabel="Remove all"
          onConfirm={() => {
            onRemoveMany([sectionRemoval.id, ...sectionRemoval.memberIds]);
            toast(`Removed section ${sectionRemoval.name}`);
          }}
          alternativeLabel="Markers only"
          onAlternative={() => onRemove(sectionRemoval.id)}
          onClose={() => setSectionRemoval(null)}
        />
      ) : null}

      {editing && editingSection ? (
        <MarkerDialog
          title="Rename group"
          description="Changes the name between the brackets of the section's markers."
          allowSeparator={false}
          initialName={editingSection.name}
          saveLabel="Rename"
          onClose={() => setEditing(null)}
          onSave={(name) => {
            if (!renameSection(editing.id, name)) return;
            renameCollapsedSection(editing.source, name);
            toast("Renamed");
          }}
        />
      ) : editing ? (
        <EditPathDialog
          item={editing}
          onClose={() => setEditing(null)}
          onSave={(next) => onUpdateItem(editing.id, next)}
        />
      ) : null}
    </>
  );
});
