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
  isPlaylistSeparator,
  isQueueAboveSeparatorAction,
  isQueueAboveSeparatorActionMany,
  usePlayerStore,
} from "@/lib/player/store";
import { toast } from "sonner";
import { MediaLinksMenu } from "@/components/player/media-links-menu";
import { MarkerDialog } from "@/components/player/marker-dialog";
import { ConfirmDialog } from "@/components/player/confirm-dialog";
import { cn } from "@/lib/utils";
import { formatTime, isNetworkMediaPath, isResolvableVideoUrl } from "@/lib/player/format";
import type { MediaItem } from "@/lib/player/types";
import {
  formatPlaylistMarker,
  parsePlaylistMarker,
  playlistSections,
  renameSectionMarker,
  sectionBlock,
  sectionDropTargets,
  sectionEnds as findSectionEnds,
  withSectionBlocks,
  type PlaylistMarker,
} from "@/lib/player/playlist-markers";
import { playerctlApi } from "@/lib/player/api";
import { seriesTitleForAnilist } from "@/lib/player/use-anilist-sync";

/** Parse EP08 / E21 style labels to a number. */
function episodeNumberFromLabel(label?: string | null): number | null {
  if (!label) return null;
  const m =
    label.match(/(?:EP|E)\s*0*(\d{1,4})\b/i) ||
    label.match(/^\s*0*(\d{1,4})\s*$/);
  if (!m) return null;
  const n = Number(m[1]);
  return Number.isFinite(n) && n >= 1 ? n : null;
}

/**
 * Episode numbers of the same aniparse series that participate in an inversion
 * in playlist order (foreign shows in between ignored). Example:
 * 2,3,6,5,9,8,12 → warn on 6,5,9,8 (12 is fine).
 * No-op without both a series title and a numeric episode.
 */
function episodeOrderWarningIds(items: MediaItem[]): Set<string> {
  const groups = new Map<string, { id: string; ep: number }[]>();
  for (const it of items) {
    const ep = episodeNumberFromLabel(it.episodeLabel);
    const title = (it.title || "").trim();
    if (ep == null || !title || !it.episodeLabel) continue;
    const key = title.toLowerCase();
    let arr = groups.get(key);
    if (!arr) {
      arr = [];
      groups.set(key, arr);
    }
    arr.push({ id: it.id, ep });
  }
  const bad = new Set<string>();
  for (const entries of groups.values()) {
    if (entries.length < 2) continue;
    for (let i = 0; i < entries.length; i++) {
      for (let j = i + 1; j < entries.length; j++) {
        if (entries[i].ep > entries[j].ep) {
          bad.add(entries[i].id);
          bad.add(entries[j].id);
        }
      }
    }
  }
  return bad;
}

type AnilistListTone = "red" | "orange" | "green" | "yellow" | null;

/** Episode number color relative to AniList progress + playlist position. */
function anilistEpisodeTone(
  ep: number,
  progress: number | null | undefined,
  opts: {
    aboveCurrent: boolean;
    isCurrent: boolean;
    /** Positions of this show's episodes in the playlist. */
    epPositions?: Array<{ ep: number; index: number }> | null;
    thisIndex?: number;
    currentIndex?: number;
  },
): AnilistListTone {
  if (progress == null || !Number.isFinite(progress)) return null;
  const p = progress as number;
  const thisIndex = opts.thisIndex ?? -1;
  const currentIndex = opts.currentIndex ?? -1;
  const positions = opts.epPositions;

  /**
   * Highlight (red/orange) only when there is a real ordering problem:
   * some episode k with progress < k < ep is missing from the path between
   * the currently playing row and this row.
   *
   * Avoid highlight only if every intermediate k appears at an index j with
   * j < thisIndex and j >= currentIndex (i.e. between current and this, when
   * this is after current). When this is at/above current, intermediates
   * cannot satisfy that window — keep the highlight for wrong order/skips.
   */
  const shouldHighlightGap = (target: number): boolean => {
    if (target <= p + 1) return false;
    if (!positions || positions.length === 0) return true;
    for (let k = p + 1; k < target; k++) {
      const locs = positions.filter((x) => x.ep === k);
      if (locs.length === 0) return true;
      if (currentIndex < 0 || thisIndex < 0) {
        if (!locs.some((x) => x.index < thisIndex)) return true;
        continue;
      }
      if (thisIndex > currentIndex) {
        // Later in queue: intermediates must sit between current and this
        if (
          !locs.some(
            (x) => x.index >= currentIndex && x.index < thisIndex,
          )
        ) {
          return true;
        }
      } else {
        // At or above current: always highlight gaps (order/skip warning)
        return true;
      }
    }
    return false;
  };

  if (opts.aboveCurrent) {
    if (p < ep && shouldHighlightGap(ep)) return "red";
    return null;
  }
  if (opts.isCurrent) {
    if (p === ep - 1 || p >= ep) return "green";
    if (p < ep - 1 && shouldHighlightGap(ep)) return "orange";
    if (p < ep - 1) return null;
    return "green";
  }
  // Already watched → blue (former yellow)
  if (p >= ep) return "yellow";
  if (p === ep - 1) return "green";
  if (p < ep - 1 && shouldHighlightGap(ep)) return "orange";
  return null;
}

/** Show-title color from MediaList status. */
function anilistTitleTone(
  inList: boolean | undefined,
  status: string | null | undefined,
  matched: boolean | undefined,
): AnilistListTone {
  if (!matched) return null;
  // Wait until list_status responds before painting "not on list"
  if (inList === undefined) return null;
  if (!inList) return "red";
  const s = (status || "").toUpperCase();
  if (s === "DROPPED") return "orange";
  if (s === "COMPLETED") return "green";
  // Watching (CURRENT) / REPEATING = normal text — the common case
  if (s === "PAUSED" || s === "PLANNING") return "yellow";
  return null;
}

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

/** Hold grip this long (without moving) to enter multi-select. */
const GRIP_LONG_PRESS_MS = 450;
/** Movement beyond this cancels long-press and starts a normal drag. */
const GRIP_MOVE_PX = 8;

/** Rows dragged together: the multi-selection, or a section with its rows. */
type DragBlock = {
  ids: Set<string>;
  /** Restricts the drop slots to those in front of these rows. */
  canDropBefore?: (index: number) => boolean;
  /** Ghost text instead of the list of dragged rows. */
  label?: { title: string; detail: string };
  /** The block contains whole sections, which keep their rows on drop. */
  keepsSections?: boolean;
};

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
  dimmed,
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
  dimmed?: boolean;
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
        if (typeof navigator !== "undefined" && "vibrate" in navigator) {
          navigator.vibrate(12);
        }
        return;
      }
      const text = copyLabel.trim();
      if (!text) return;
      void (async () => {
        try {
          await navigator.clipboard.writeText(text);
          toast("Copied to clipboard");
          if (typeof navigator !== "undefined" && "vibrate" in navigator) {
            navigator.vibrate(10);
          }
        } catch {
          toast.error("Could not copy");
        }
      })();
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
        if (typeof navigator !== "undefined" && "vibrate" in navigator) navigator.vibrate(12);
      } else if (finalOffset >= SWIPE_THRESHOLD) {
        onSwipeToggleSelect();
        if (typeof navigator !== "undefined" && "vibrate" in navigator) navigator.vibrate(12);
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
        dimmed && "opacity-40",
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
            : active && !dimmed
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

const COLLAPSED_SECTIONS_KEY = "pctl-collapsed-sections";

function loadCollapsedSections(): Set<string> {
  try {
    const raw = JSON.parse(localStorage.getItem(COLLAPSED_SECTIONS_KEY) ?? "[]");
    return new Set(Array.isArray(raw) ? raw.filter((v) => typeof v === "string") : []);
  } catch {
    return new Set();
  }
}

function saveCollapsedSections(lines: Set<string>) {
  try {
    localStorage.setItem(COLLAPSED_SECTIONS_KEY, JSON.stringify([...lines]));
  } catch {
    /* private mode / quota: collapse state just is not remembered */
  }
}

/**
 * Pointer-driven reorder (no dnd-kit).
 * Overlay position updates via DOM (no React per-frame); insert index only
 * setState when the slot changes — list length does not affect drag FPS.
 *
 * Multi-select: long-press the grip (without moving) to enter selection mode.
 */
export const Playlist = memo(function Playlist({
  items,
  currentId,
  playing,
  onPlay,
  onRemove,
  onReorder,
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
  onReorder: (from: number, to: number) => void;
  onPlayNext: (id: string) => void;
  onMoveToEnd: (id: string) => void;
  onPlayNextMany: (ids: string[]) => void;
  onMoveToEndMany: (ids: string[]) => void;
  onRemoveMany: (ids: string[]) => void;
  onReorderMany: (ids: string[], to: number) => void;
  onUpdateItem: (id: string, nextRaw: string) => void;
  onSelectionChange?: (state: { selecting: boolean; selectedIds: string[] }) => void;
  /** Increment to force-exit multi-select (e.g. after header Next/Delete). */
  selectionClearEpoch?: number;
  anilistUsername?: string;
  anilistLoggedIn?: boolean;
  onAddPath?: (path: string) => boolean;
}) {
  const [editing, setEditing] = useState<MediaItem | null>(null);
  /** Row index the new marker goes below, while the add-marker dialog is open. */
  const [markerAfter, setMarkerAfter] = useState<number | null>(null);
  /** Marker lines of collapsed sections, remembered across reloads. */
  const [collapsedSections, setCollapsedSections] = useState(loadCollapsedSections);
  const toggleSection = useCallback(
    (index: number) => {
      const line = items[index]?.source;
      if (!line) return;
      setCollapsedSections((prev) => {
        const next = new Set(prev);
        if (!next.delete(line)) next.add(line);
        saveCollapsedSections(next);
        return next;
      });
    },
    [items],
  );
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
  /** source → AniList match (server-side, cached there) + list status (logged in only) */
  type AnilistRowInfo = {
    mediaId?: number;
    coverImage?: string;
    matched: boolean;
    inList?: boolean;
    progress?: number | null;
    status?: string | null;
    /** Episode after anime-relations (continuous → cour-local). */
    effectiveEpisode?: number;
  };
  const [anilistInfo, setAnilistInfo] = useState<Record<string, AnilistRowInfo>>({});
  /** Bumped when user flushes AniList list cache from settings. */
  const [anilistRefreshTick, setAnilistRefreshTick] = useState(0);
  const anilistForceFreshRef = useRef(false);
  useEffect(() => {
    const onFlush = () => {
      anilistForceFreshRef.current = true;
      setAnilistInfo({});
      setAnilistRefreshTick((n) => n + 1);
    };
    window.addEventListener("pctl-anilist-cache-flushed", onFlush);
    return () => window.removeEventListener("pctl-anilist-cache-flushed", onFlush);
  }, []);
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  /** Shared horizontal swipe offset for all selected rows while multi-selecting. */
  const [bulkSwipeOffset, setBulkSwipeOffset] = useState(0);
  const [bulkSwiping, setBulkSwiping] = useState(false);

  // Match titles → covers; when logged in also MediaList progress/status for color hints.
  useEffect(() => {
    let cancelled = false;
    const run = async () => {
      const pending = items.filter((it) => !/^\s*-{10,}/.test(it.source));
      const titleBySource = new Map<string, string>();
      for (const it of pending) {
        const title = seriesTitleForAnilist(it);
        if (title && title.length >= 2) titleBySource.set(it.source, title);
      }
      if (titleBySource.size === 0) return;

      const next: Record<string, AnilistRowInfo> = {};
      try {
        const batch = await playerctlApi.anilistMatchBatch([
          ...new Set(titleBySource.values()),
        ]);
        if (cancelled) return;
        if (batch.rateLimited && !batch.results) return;

        const mediaIds: number[] = [];
        const sourceByMedia = new Map<number, string[]>();
        for (const [source, title] of titleBySource) {
          const res = batch.results?.[title];
          if (
            !res ||
            res.rateLimited ||
            res.mode === "rate_limited" ||
            res.mode === "unavailable"
          ) {
            continue;
          }
          const mid = typeof res.id === "number" ? res.id : undefined;
          next[source] = {
            matched: Boolean(res.matched),
            mediaId: mid,
            coverImage: res.coverImage || undefined,
          };
          if (res.matched && mid != null) {
            mediaIds.push(mid);
            const arr = sourceByMedia.get(mid) || [];
            arr.push(source);
            sourceByMedia.set(mid, arr);
          }
        }

        if (anilistLoggedIn && mediaIds.length > 0) {
          try {
            const fresh = anilistForceFreshRef.current;
            anilistForceFreshRef.current = false;
            const episodes: Record<number, number> = {};
            const items: { mediaId: number; episode: number }[] = [];
            for (const it of pending) {
              const mid = next[it.source]?.mediaId;
              const ep = episodeNumberFromLabel(it.episodeLabel);
              if (mid != null && ep != null) {
                episodes[mid] = ep;
                items.push({ mediaId: mid, episode: ep });
              }
            }
            const st = await playerctlApi.anilistListStatus(
              [...new Set(mediaIds)],
              { bypassCache: fresh, episodes, items },
            );
            if (cancelled) return;
            for (const [midStr, info] of Object.entries(st.results || {})) {
              const mid = Number(midStr);
              for (const source of sourceByMedia.get(mid) || []) {
                const prev = next[source] || { matched: true, mediaId: mid };
                next[source] = {
                  ...prev,
                  inList: info.inList,
                  progress: info.progress,
                  status: info.status,
                };
              }
            }
            // Continuous → local episode (Teekyuu 79 → 7) for coloring
            const redirects = st.redirects || {};
            for (const it of pending) {
              const mid = next[it.source]?.mediaId;
              const ep = episodeNumberFromLabel(it.episodeLabel);
              if (mid == null || ep == null) continue;
              const r = redirects[`${mid}:${ep}`];
              if (!r) continue;
              const prev = next[it.source] || { matched: true, mediaId: mid };
              next[it.source] = {
                ...prev,
                mediaId: r.mediaId ?? prev.mediaId,
                effectiveEpisode: r.episode,
                inList: r.inList ?? prev.inList,
                progress: r.progress ?? prev.progress,
                status: r.status ?? prev.status,
                coverImage: r.coverImage || prev.coverImage,
              };
            }
          } catch {
            /* covers still useful */
          }
        }
      } catch {
        /* ignore */
      }
      if (!cancelled && Object.keys(next).length) {
        setAnilistInfo((prev) => ({ ...prev, ...next }));
      }
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [anilistLoggedIn, items, anilistRefreshTick]);
  const onSharedSwipeOffset = useCallback((offset: number, swiping: boolean) => {
    setBulkSwipeOffset(offset);
    setBulkSwiping(swiping);
  }, []);

  const listRef = useRef<HTMLUListElement>(null);
  const [missingLocalSources, setMissingLocalSources] = useState<Set<string>>(
    () => new Set(),
  );
  const insertIntoPlaylist = usePlayerStore((s) => s.insertIntoPlaylist);
  const insertSection = usePlayerStore((s) => s.insertSection);
  const renameSection = usePlayerStore((s) => s.renameSection);
  const moveWithSections = usePlayerStore((s) => s.moveWithSections);
  /** Keeps a renamed section collapsed, as the state is keyed by its marker line. */
  const renameCollapsedSection = useCallback((line: string, name: string) => {
    setCollapsedSections((prev) => {
      if (!prev.has(line)) return prev;
      const next = new Set(prev);
      next.delete(line);
      next.add(renameSectionMarker(line, name));
      saveCollapsedSections(next);
      return next;
    });
  }, []);

  // Red text for local files not found under mediaSearchDirectories
  useEffect(() => {
    let cancelled = false;
    const paths = items
      .map((it) => it.source)
      .filter(
        (s) =>
          s &&
          !isPlaylistSeparator(s) &&
          !isResolvableVideoUrl(s) &&
          !isNetworkMediaPath(s),
      );
    if (paths.length === 0) {
      setMissingLocalSources(new Set());
      return;
    }
    // Interval, event and effect checks overlap; only the newest may apply,
    // or a slow older answer would restore rows that turned white meanwhile.
    let latest = 0;
    const check = () => {
      const seq = ++latest;
      void playerctlApi.mediaAvailable(paths).then(
        (r) => {
          if (cancelled || seq !== latest || !r?.available) return;
          const miss = new Set<string>();
          for (const p of paths) {
            const base = p.replace(/\\/g, "/").split("/").pop() || p;
            const av = r.available[p] ?? r.available[base];
            if (av === false) {
              miss.add(p);
              miss.add(base);
              miss.add(base.toLowerCase());
            }
          }
          setMissingLocalSources(miss);
        },
        () => {},
      );
    };
    check();
    const onAvail = () => check();
    window.addEventListener("simulplay-media-available", onAvail);
    // Availability check only — full media-dir rescan is throttled to 10min
    // server-side and force-triggered on switch to a missing item.
    // currentId re-runs the check on every switch, so a row that mpv just
    // opened turns white right away.
    const id = window.setInterval(check, 30000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
      window.removeEventListener("simulplay-media-available", onAvail);
    };
  }, [items, currentId]);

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
  const overlayRef = useRef<HTMLDivElement>(null);
  const dragFromRef = useRef<number | null>(null);
  const insertRef = useRef<number | null>(null);
  /** Vertical mids of the visible rows; collapsed rows cannot be drop targets. */
  const rowTopsRef = useRef<{ index: number; mid: number }[]>([]);
  /** Height of the gap the dragged row leaves behind. */
  const rowHeightRef = useRef(52);
  const longPressTimerRef = useRef<number | null>(null);
  const longPressFiredRef = useRef(false);

  const clearLongPress = () => {
    if (longPressTimerRef.current != null) {
      window.clearTimeout(longPressTimerRef.current);
      longPressTimerRef.current = null;
    }
  };

  /** Anchor for Shift+click range selection. */
  const selectAnchorRef = useRef<string | null>(null);

  const exitSelect = useCallback(() => {
    setSelecting(false);
    setSelectedIds(new Set());
    selectAnchorRef.current = null;
  }, []);

  const enterSelect = useCallback((seedId: string) => {
    setSelecting(true);
    setSelectedIds(new Set([seedId]));
    selectAnchorRef.current = seedId;
    if (typeof navigator !== "undefined" && "vibrate" in navigator) navigator.vibrate(14);
  }, []);

  const toggleSelect = useCallback((id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      if (next.size === 0) {
        // Deselecting the last item leaves multi-select entirely
        setSelecting(false);
        selectAnchorRef.current = null;
      } else {
        selectAnchorRef.current = id;
      }
      return next;
    });
  }, []);

  /** Shift+click: start multi-select, or select the inclusive range from the anchor. */
  const shiftSelect = useCallback(
    (id: string) => {
      if (!selecting) {
        enterSelect(id);
        return;
      }
      const anchor = selectAnchorRef.current;
      const a = anchor != null ? items.findIndex((i) => i.id === anchor) : -1;
      const b = items.findIndex((i) => i.id === id);
      if (a < 0 || b < 0) {
        toggleSelect(id);
        return;
      }
      const lo = Math.min(a, b);
      const hi = Math.max(a, b);
      const range = new Set(items.slice(lo, hi + 1).map((i) => i.id));
      setSelectedIds(range);
      // Keep original anchor so further Shift+clicks extend from the same end.
    },
    [selecting, items, enterSelect, toggleSelect],
  );

  // Drop stale ids if the playlist changes under us; exit if none left
  useEffect(() => {
    if (!selecting) return;
    const live = new Set(items.map((i) => i.id));
    setSelectedIds((prev) => {
      const next = new Set<string>();
      for (const id of prev) {
        if (live.has(id)) next.add(id);
      }
      if (next.size === 0) {
        setSelecting(false);
        return next;
      }
      if (next.size === prev.size) {
        let same = true;
        for (const id of prev) {
          if (!next.has(id)) {
            same = false;
            break;
          }
        }
        if (same) return prev;
      }
      return next;
    });
  }, [items, selecting]);

  // Click outside the playlist exits multi-select.
  // Important: only clear on a tap (pointerup with almost no movement).
  // pointerdown-based clearing was wiping selection on touch-scroll gestures
  // (finger starts on chrome / moves off the <ul> while scrolling).
  useEffect(() => {
    if (!selecting) return;
    let x = 0;
    let y = 0;
    const onDown = (e: PointerEvent) => {
      x = e.clientX;
      y = e.clientY;
    };
    const onUp = (e: PointerEvent) => {
      if (Math.abs(e.clientX - x) > 10 || Math.abs(e.clientY - y) > 10) return;
      const t = e.target;
      if (!(t instanceof Element)) return;
      if (t.closest("[data-playlist-root]")) return;
      if (t.closest("[data-playlist-selection-actions]")) return;
      exitSelect();
    };
    document.addEventListener("pointerdown", onDown, true);
    document.addEventListener("pointerup", onUp, true);
    return () => {
      document.removeEventListener("pointerdown", onDown, true);
      document.removeEventListener("pointerup", onUp, true);
    };
  }, [selecting, exitSelect]);

  // Tell parent so Add can become Delete / Next
  useEffect(() => {
    onSelectionChange?.({
      selecting,
      selectedIds: items.filter((i) => selectedIds.has(i.id)).map((i) => i.id),
    });
  }, [selecting, selectedIds, items, onSelectionChange]);

  useEffect(() => {
    if (selectionClearEpoch > 0) exitSelect();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional external clear signal
  }, [selectionClearEpoch]);

  const selectedList = items.filter((i) => selectedIds.has(i.id)).map((i) => i.id);
  const selectedCount = selectedList.length;
  const selectedIdsRef = useRef(selectedIds);
  selectedIdsRef.current = selectedIds;
  const multiDragRef = useRef(false);
  /** Rows of the block being dragged, while `multiDragRef` is set. */
  const dragIdsRef = useRef<Set<string>>(new Set());
  const canDropBeforeRef = useRef<((index: number) => boolean) | null>(null);
  const keepsSectionsRef = useRef(false);
  /** Measured height of the dragged block (rows + gaps), px. */
  const multiBlockHeightRef = useRef(0);

  const cacheRowMetrics = () => {
    const root = listRef.current;
    if (!root) return;
    const rows = root.querySelectorAll<HTMLElement>("[data-playlist-index]");
    const tops: { index: number; mid: number }[] = [];
    rows.forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.height === 0) return;
      const index = Number(el.dataset.playlistIndex);
      tops.push({ index, mid: r.top + r.height / 2 });
      // Marker rows are shorter than media rows, so no average height fits.
      if (index === dragFromRef.current) {
        rowHeightRef.current = r.height + (parseFloat(getComputedStyle(root).rowGap) || 0);
      }
    });
    rowTopsRef.current = tops;
  };

  const insertIndexFromY = (clientY: number) => {
    for (const { index, mid } of rowTopsRef.current) {
      if (clientY < mid) return index;
    }
    return items.length;
  };

  /**
   * Slide neighbors via direct DOM transforms (only when insert slot changes).
   * Does not re-render 70 rows on every pointermove — same cost model as indicator-only.
   */
  const applyRowShifts = (from: number, insert: number) => {
    const root = listRef.current;
    if (!root) return;
    const h = rowHeightRef.current;
    const rows = root.querySelectorAll<HTMLElement>("[data-playlist-index]");
    rows.forEach((el) => {
      const i = Number(el.dataset.playlistIndex);
      let y = 0;
      if (i === from) {
        el.style.opacity = "0.35";
        el.style.transform = "";
        el.style.transition = "opacity 80ms ease";
        return;
      }
      // Moving down: rows between source and gap shift up into the hole
      if (from < insert && i > from && i < insert) y = -h;
      // Moving up: rows between gap and source shift down
      else if (from > insert && i >= insert && i < from) y = h;
      el.style.opacity = "";
      el.style.transition = "transform 140ms ease";
      el.style.transform = y ? `translate3d(0, ${y}px, 0)` : "";
    });
  };

  const clearRowShifts = () => {
    const root = listRef.current;
    if (!root) return;
    root.querySelectorAll<HTMLElement>("[data-playlist-index]").forEach((el) => {
      el.style.transform = "";
      el.style.opacity = "";
      el.style.transition = "";
      el.style.height = "";
      el.style.overflow = "";
      el.style.margin = "";
      el.style.padding = "";
      el.style.borderWidth = "";
      el.style.minHeight = "";
      el.style.display = "";
    });
  };

  /** Continuous edge auto-scroll while dragging (common list UX). */
  const autoScrollRafRef = useRef<number | null>(null);
  const lastPointerYRef = useRef(0);
  // Ref-based tick avoids stale closures over cacheRowMetrics / insert helpers
  const autoScrollTickRef = useRef<() => void>(() => {});

  const stopAutoScroll = useCallback(() => {
    if (autoScrollRafRef.current != null) {
      cancelAnimationFrame(autoScrollRafRef.current);
      autoScrollRafRef.current = null;
    }
  }, []);

  autoScrollTickRef.current = () => {
    autoScrollRafRef.current = null;
    if (dragFromRef.current == null) return;

    // Walk up and use whichever element actually scrolls (column on md+, page on mobile).
    // Do not match Tailwind class names — "md:overflow-y-auto" ≠ "overflow-y-auto".
    let scroller: HTMLElement | null = listRef.current;
    let found: HTMLElement | null = null;
    while (scroller) {
      const style = window.getComputedStyle(scroller);
      const oy = style.overflowY;
      if (
        (oy === "auto" || oy === "scroll" || oy === "overlay") &&
        scroller.scrollHeight > scroller.clientHeight + 1
      ) {
        found = scroller;
        break;
      }
      scroller = scroller.parentElement;
    }
    const el =
      found ??
      ((document.scrollingElement ?? document.documentElement) as HTMLElement);

    const y = lastPointerYRef.current;
    const isDoc =
      el === document.scrollingElement ||
      el === document.documentElement ||
      el === document.body;
    const rect = isDoc
      ? { top: 0, bottom: window.innerHeight }
      : el.getBoundingClientRect();

    const EDGE = 64;
    const MAX_PX = 22;
    let dy = 0;
    if (y < rect.top + EDGE) {
      const t = Math.min(1, Math.max(0, (rect.top + EDGE - y) / EDGE));
      dy = -Math.ceil(MAX_PX * t * t);
    } else if (y > rect.bottom - EDGE) {
      const t = Math.min(1, Math.max(0, (y - (rect.bottom - EDGE)) / EDGE));
      dy = Math.ceil(MAX_PX * t * t);
    }

    if (dy !== 0) {
      const prev = el.scrollTop;
      el.scrollTop = prev + dy;
      if (el.scrollTop === prev && isDoc) {
        window.scrollBy(0, dy);
      }
      // Layout shifted — refresh hit targets and gap under the pointer
      if (multiDragRef.current) {
        const selected = dragIdsRef.current;
        cacheDropSlots(selected);
        const next = insertAmongUnselectedFromY(y);
        if (next !== insertRef.current) {
          insertRef.current = next;
          applyMultiRowShifts(selected, next);
        }
      } else {
        cacheRowMetrics();
        const from = dragFromRef.current;
        const next = insertIndexFromY(y);
        if (from != null && next !== insertRef.current) {
          insertRef.current = next;
          applyRowShifts(from, next);
        }
      }
    }

    autoScrollRafRef.current = requestAnimationFrame(() => autoScrollTickRef.current());
  };

  const ensureAutoScroll = useCallback((clientY: number) => {
    lastPointerYRef.current = clientY;
    if (autoScrollRafRef.current == null) {
      autoScrollRafRef.current = requestAnimationFrame(() => autoScrollTickRef.current());
    }
  }, []);

  const endDrag = useCallback(() => {
    const from = dragFromRef.current;
    const indicator = insertRef.current;
    const wasMulti = multiDragRef.current;
    const keepsSections = keepsSectionsRef.current;
    const multiIds = wasMulti
      ? items.filter((i) => dragIdsRef.current.has(i.id)).map((i) => i.id)
      : null;
    stopAutoScroll();
    dragFromRef.current = null;
    insertRef.current = null;
    multiDragRef.current = false;
    canDropBeforeRef.current = null;
    keepsSectionsRef.current = false;
    setDragFrom(null);
    clearRowShifts();
    if (overlayRef.current) overlayRef.current.style.display = "none";

    document.documentElement.style.overscrollBehavior = "";
    document.body.style.overscrollBehavior = "";
    document.body.style.touchAction = "";

    if (indicator == null) return;

    if (wasMulti && multiIds && multiIds.length > 0) {
      // `indicator` is an index among non-selected rows
      if (keepsSections) moveWithSections(multiIds, indicator);
      else onReorderMany(multiIds, indicator);
      return;
    }

    if (from == null) return;
    let to = indicator;
    if (from < indicator) to = indicator - 1;
    if (to === from || to < 0 || to >= items.length) return;
    onReorder(from, to);
  }, [items, moveWithSections, onReorder, onReorderMany, stopAutoScroll]);

  /**
   * Multi-drag drop slots: the top edge of each unselected row the block may
   * drop in front of, and the bottom of the list. The slot nearest to the
   * pointer wins, so that a block that must not enter a section switches
   * from in front of it to behind it at its middle.
   * Measured with transforms cleared so the open gap does not skew targets.
   */
  const multiDropSlotsRef = useRef<{ rank: number; y: number }[]>([]);
  const multiUnselectedCountRef = useRef(0);

  /**
   * Pixel height freed in the list when the selection is taken out of flow.
   * Measured as a real before/after layout delta so flex gap, borders, and
   * subpixels are exact (summing heights + (n-1)×gap under-counts by ~1 gap).
   */
  const measureMultiBlockHeight = (selected: Set<string>) => {
    const root = listRef.current;
    if (!root || selected.size === 0) return 0;
    const rows = root.querySelectorAll<HTMLElement>("[data-playlist-index]");
    const targets: HTMLElement[] = [];
    rows.forEach((el) => {
      const i = Number(el.dataset.playlistIndex);
      if (selected.has(items[i]?.id ?? "")) targets.push(el);
    });
    if (targets.length === 0) return 0;
    const before = root.getBoundingClientRect().height;
    for (const el of targets) el.style.display = "none";
    const after = root.getBoundingClientRect().height;
    for (const el of targets) el.style.display = "";
    return Math.max(0, before - after);
  };

  const cacheDropSlots = (selected: Set<string>) => {
    const root = listRef.current;
    if (!root) return;
    const slots: { rank: number; y: number }[] = [];
    // Rank counts collapsed rows too, as it is an index among all unselected rows.
    let rank = 0;
    let bottom: number | null = null;
    root.querySelectorAll<HTMLElement>("[data-playlist-index]").forEach((el) => {
      const i = Number(el.dataset.playlistIndex);
      if (selected.has(items[i]?.id ?? "")) return;
      const prevT = el.style.transform;
      el.style.transform = "";
      const r = el.getBoundingClientRect();
      if (r.height > 0) {
        if (canDropBeforeRef.current?.(i) ?? true) slots.push({ rank, y: r.top });
        bottom = r.bottom;
      }
      el.style.transform = prevT;
      rank += 1;
    });
    if (bottom != null) slots.push({ rank, y: bottom });
    multiDropSlotsRef.current = slots;
    multiUnselectedCountRef.current = rank;
  };

  const insertAmongUnselectedFromY = (clientY: number) => {
    let best: { rank: number; y: number } | undefined;
    for (const slot of multiDropSlotsRef.current) {
      if (!best || Math.abs(clientY - slot.y) < Math.abs(clientY - best.y)) best = slot;
    }
    return best?.rank ?? multiUnselectedCountRef.current;
  };

  /**
   * Hide selected rows with display:none (drops them from flex + gap), then
   * open exactly the measured block height among the remaining rows.
   */
  const applyMultiRowShifts = (selected: Set<string>, insertAmong: number) => {
    const root = listRef.current;
    if (!root) return;
    const blockH = multiBlockHeightRef.current;
    const rows = root.querySelectorAll<HTMLElement>("[data-playlist-index]");
    let keptRank = 0;
    const ranks: number[] = [];
    for (let i = 0; i < items.length; i++) {
      if (selected.has(items[i]!.id)) ranks[i] = -1;
      else {
        ranks[i] = keptRank;
        keptRank += 1;
      }
    }
    rows.forEach((el) => {
      const i = Number(el.dataset.playlistIndex);
      if (selected.has(items[i]?.id ?? "")) {
        el.style.display = "none";
        el.style.transform = "";
        el.style.opacity = "";
        return;
      }
      const rank = ranks[i] ?? 0;
      const y = rank >= insertAmong ? blockH : 0;
      el.style.display = "";
      el.style.opacity = "";
      el.style.transition = "transform 140ms ease";
      el.style.transform = y ? `translate3d(0, ${y}px, 0)` : "";
    });
  };

  const fillMultiOverlay = (selected: Set<string>) => {
    const overlay = overlayRef.current;
    if (!overlay) return;
    const host = overlay.querySelector("[data-overlay-rows]");
    if (!host) return;
    host.replaceChildren();
    for (const item of items) {
      if (!selected.has(item.id)) continue;
      const row = document.createElement("div");
      row.className = "flex min-w-0 items-baseline gap-1.5";
      const title = document.createElement("span");
      title.className = "min-w-0 truncate text-sm font-medium";
      title.textContent = item.title;
      row.appendChild(title);
      if (item.episodeLabel) {
        const ep = document.createElement("span");
        ep.className =
          "shrink-0 font-mono text-xs font-semibold text-muted-foreground";
        ep.textContent = item.episodeLabel;
        row.appendChild(ep);
      }
      host.appendChild(row);
    }
  };

  const beginDrag = useCallback(
    (
      index: number,
      event: ReactPointerEvent<HTMLButtonElement> | PointerEvent,
      block: DragBlock | null,
    ) => {
      const multi = block != null;
      multiDragRef.current = multi;
      dragFromRef.current = index;
      const selected = block?.ids ?? new Set<string>();
      dragIdsRef.current = selected;
      canDropBeforeRef.current = block?.canDropBefore ?? null;
      keepsSectionsRef.current = !!block?.keepsSections;
      const clientX = "clientX" in event ? event.clientX : 0;
      const clientY = "clientY" in event ? event.clientY : 0;

      if (multi) {
        // Measure real block size while rows are still fully laid out
        multiBlockHeightRef.current = measureMultiBlockHeight(selected);
        // Hide selected (display:none → no flex gap ghosts), pack unselected, open gap
        applyMultiRowShifts(selected, 0);
        cacheDropSlots(selected);
        const among = insertAmongUnselectedFromY(clientY);
        insertRef.current = among;
        applyMultiRowShifts(selected, among);
      } else {
        multiBlockHeightRef.current = 0;
        insertRef.current = index;
        setDragFrom(index);
        cacheRowMetrics();
        applyRowShifts(index, index);
      }

      // Prevent pull-to-refresh / swipe navigation, but do NOT lock body
      // overflow — on mobile the document is the playlist scroller, and
      // overflow:hidden would make edge auto-scroll impossible.
      document.documentElement.style.overscrollBehavior = "none";
      document.body.style.overscrollBehavior = "none";
      document.body.style.touchAction = "none";

      const overlay = overlayRef.current;
      const item = items[index];
      if (overlay) {
        overlay.style.display = "flex";
        overlay.style.transform = `translate3d(${clientX + 8}px, ${clientY - 20}px, 0)`;
        const single = overlay.querySelector("[data-overlay-single]") as HTMLElement | null;
        const multiHost = overlay.querySelector("[data-overlay-rows]") as HTMLElement | null;
        const label = block?.label ?? (block || !item ? null : {
          title: item.title,
          detail: item.episodeLabel ?? "",
        });
        if (label) {
          if (multiHost) {
            multiHost.style.display = "none";
            multiHost.replaceChildren();
          }
          if (single) single.style.display = "flex";
          const titleEl = overlay.querySelector("[data-overlay-title]");
          const epEl = overlay.querySelector("[data-overlay-ep]");
          if (titleEl) titleEl.textContent = label.title;
          if (epEl) epEl.textContent = label.detail;
        } else if (multi) {
          if (single) single.style.display = "none";
          if (multiHost) multiHost.style.display = "flex";
          fillMultiOverlay(selected);
        }
      }

      if (typeof navigator !== "undefined" && "vibrate" in navigator) navigator.vibrate(8);
      // Kick the auto-scroll loop immediately (pointer may already be at an edge)
      lastPointerYRef.current = clientY;
      if (autoScrollRafRef.current == null) {
        autoScrollRafRef.current = requestAnimationFrame(() => autoScrollTickRef.current());
      }
    },
    [items],
  );

  /** A section start marker drags its rows and closing marker along. */
  const sectionDragBlock = useCallback(
    (index: number): DragBlock | null => {
      const marker = parsePlaylistMarker(items[index]?.source ?? "");
      if (marker?.kind !== "section") return null;
      const lines = items.map((it) => it.source);
      const block = sectionBlock(lines, index);
      const size = block.filter((i) => !parsePlaylistMarker(lines[i]!)).length;
      return {
        ids: new Set(block.map((i) => items[i]!.id)),
        canDropBefore: sectionDropTargets(lines),
        label: { title: marker.name, detail: String(size) },
        keepsSections: true,
      };
    },
    [items],
  );

  /** The selection, with the rows of its sections, which drop only outside of others. */
  const selectionDragBlock = useCallback((): DragBlock => {
    const selected = selectedIdsRef.current;
    const lines = items.map((it) => it.source);
    const indices = new Set<number>();
    items.forEach((it, i) => {
      if (selected.has(it.id)) indices.add(i);
    });
    if (![...indices].some((i) => parsePlaylistMarker(lines[i]!)?.kind === "section")) {
      return { ids: selected };
    }
    return {
      ids: new Set([...withSectionBlocks(lines, indices)].map((i) => items[i]!.id)),
      canDropBefore: sectionDropTargets(lines),
      keepsSections: true,
    };
  }, [items]);

  const onGripPointerDown = useCallback(
    (index: number, event: ReactPointerEvent<HTMLButtonElement>) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();

      const pointerId = event.pointerId;
      const target = event.currentTarget;
      const startX = event.clientX;
      const startY = event.clientY;
      let dragging = false;
      let moved = false;
      let finished = false;
      longPressFiredRef.current = false;
      const item = items[index];
      const inSelectMode = selecting;
      const grippedSelected = !!(item && selectedIdsRef.current.has(item.id));

      clearLongPress();
      if (!inSelectMode) {
        longPressTimerRef.current = window.setTimeout(() => {
          longPressTimerRef.current = null;
          longPressFiredRef.current = true;
          if (item) enterSelect(item.id);
        }, GRIP_LONG_PRESS_MS);
      }

      // Prefer capture, but never rely on the grip remaining in the DOM —
      // multi-drag sets display:none on selected rows, which makes Firefox
      // drop capture without always delivering pointerup to the target.
      try {
        target.setPointerCapture(pointerId);
      } catch {
        /* ignore */
      }

      const cleanup = () => {
        document.removeEventListener("pointermove", onMove);
        document.removeEventListener("pointerup", onUp);
        document.removeEventListener("pointercancel", onUp);
        target.removeEventListener("lostpointercapture", onLostCapture);
        try {
          if (target.hasPointerCapture?.(pointerId)) {
            target.releasePointerCapture(pointerId);
          }
        } catch {
          /* ignore */
        }
      };

      const finish = () => {
        if (finished) return;
        finished = true;
        clearLongPress();
        cleanup();
        if (dragging) {
          endDrag();
          return;
        }
        // Multi-select only: zero-movement grip click toggles that row.
        if (inSelectMode && !moved && !longPressFiredRef.current && item) {
          toggleSelect(item.id);
        }
      };

      const onMove = (e: PointerEvent) => {
        if (e.pointerId !== pointerId) return;
        if (longPressFiredRef.current && !dragging) return;
        const dx = e.clientX - startX;
        const dy = e.clientY - startY;
        if (Math.abs(dx) > GRIP_MOVE_PX || Math.abs(dy) > GRIP_MOVE_PX) {
          moved = true;
        }
        if (!dragging && moved) {
          clearLongPress();
          // In select mode, only selected grips start a multi-drag; unselected
          // grips stay clickable for toggle (handled on pointerup).
          if (inSelectMode && !grippedSelected) return;
          dragging = true;
          beginDrag(
            index,
            e,
            inSelectMode ? selectionDragBlock() : sectionDragBlock(index),
          );
        }
        if (!dragging) return;

        if (overlayRef.current) {
          overlayRef.current.style.transform = `translate3d(${e.clientX + 8}px, ${e.clientY - 20}px, 0)`;
        }
        // Edge auto-scroll of the playlist column (viewport-relative scroller edges)
        ensureAutoScroll(e.clientY);

        if (multiDragRef.current) {
          const next = insertAmongUnselectedFromY(e.clientY);
          if (next !== insertRef.current) {
            insertRef.current = next;
            applyMultiRowShifts(dragIdsRef.current, next);
          }
        } else {
          const next = insertIndexFromY(e.clientY);
          if (next !== insertRef.current) {
            insertRef.current = next;
            const from = dragFromRef.current;
            if (from != null) applyRowShifts(from, next);
          }
        }
      };

      const onUp = (e: PointerEvent) => {
        if (e.pointerId !== pointerId) return;
        finish();
      };

      const onLostCapture = (e: PointerEvent) => {
        if (e.pointerId !== pointerId) return;
        // Firefox: display:none on the capturing grip drops capture mid-drag.
        // Document listeners still receive move/up; only finish if the pointer
        // is already up (buttons === 0). Otherwise keep going via document.
        if (e.buttons === 0) finish();
      };

      document.addEventListener("pointermove", onMove);
      document.addEventListener("pointerup", onUp);
      document.addEventListener("pointercancel", onUp);
      target.addEventListener("lostpointercapture", onLostCapture);
    },
    [
      items,
      selecting,
      enterSelect,
      beginDrag,
      endDrag,
      toggleSelect,
      ensureAutoScroll,
      sectionDragBlock,
      selectionDragBlock,
    ],
  );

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

  // Episode positions per AniList mediaId (order-aware gap detection).
  const epPositionsByMedia = new Map<
    number,
    Array<{ ep: number; index: number }>
  >();
  if (anilistLoggedIn) {
    items.forEach((it, index) => {
      const info = anilistInfo[it.source];
      const mid = info?.mediaId;
      const ep =
        info?.effectiveEpisode ?? episodeNumberFromLabel(it.episodeLabel);
      if (mid == null || ep == null) return;
      let arr = epPositionsByMedia.get(mid);
      if (!arr) {
        arr = [];
        epPositionsByMedia.set(mid, arr);
      }
      arr.push({ ep, index });
    });
  }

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
            dimmed={dragFrom === index || (multiDragRef.current && selectedIds.has(item.id))}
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
            missingLocal={(() => {
              const src = item.source || "";
              const base = src.replace(/\\/g, "/").split("/").pop() || "";
              return (
                missingLocalSources.has(src) ||
                missingLocalSources.has(base) ||
                missingLocalSources.has(base.toLowerCase())
              );
            })()}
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
                  setBulkSwipeOffset(0);
                  setBulkSwiping(false);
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
              setBulkSwipeOffset(0);
              setBulkSwiping(false);
            }}
          />
          );
        })}
      </ul>

      {/* Drag ghost — positioned via transform only, no React re-renders on move */}
      <div
        ref={overlayRef}
        className="pointer-events-none fixed top-0 left-0 z-[100] hidden max-w-sm items-start gap-2 rounded-xl border border-border bg-background px-3 py-2.5 shadow-lg will-change-transform"
        style={{ transform: "translate3d(-9999px,-9999px,0)" }}
        aria-hidden
      >
        <GripVertical className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
        <div className="min-w-0 flex-1">
          <div data-overlay-single className="flex min-w-0 items-baseline gap-1.5">
            <span data-overlay-title className="min-w-0 truncate text-sm font-medium" />
            <span
              data-overlay-ep
              className="shrink-0 font-mono text-xs font-semibold text-muted-foreground"
            />
          </div>
          <div
            data-overlay-rows
            className="hidden max-h-[40vh] min-w-0 flex-col gap-0.5 overflow-hidden"
          />
        </div>
      </div>

      {markerAfter != null ? (
        <MarkerDialog
          title="Add marker"
          description="Adds an empty section with this name, or a plain separator when left empty."
          allowSeparator
          onClose={() => setMarkerAfter(null)}
          onSave={(name) => {
            const added = name.trim()
              ? insertSection(name, [], markerAfter + 1)
              : insertIntoPlaylist(
                  markerAfter + 1,
                  formatPlaylistMarker("", items.map((it) => it.source)),
                );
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
