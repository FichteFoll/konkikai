import {
  memo,
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
} from "react";
import {
  Check,
  GripVertical,
  ListPlus,
  MoreVertical,
  Pencil,
  Trash2,
} from "lucide-react";
import {
  isQueueAboveSeparatorAction,
  isQueueAboveSeparatorActionMany,
} from "@/lib/player/store";
import { toast } from "sonner";
import { playerctlApi } from "@/lib/player/api";
import { cn } from "@/lib/utils";
import { formatTime } from "@/lib/player/format";
import type { MediaItem } from "@/lib/player/types";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

const SWIPE_THRESHOLD = 72;
/** Hold row body this long (without moving) to copy the parsed title. */
const COPY_LONG_PRESS_MS = 480;

/** Hold grip this long (without moving) to enter multi-select. */
const GRIP_LONG_PRESS_MS = 450;
/** Movement beyond this cancels long-press and starts a normal drag. */
const GRIP_MOVE_PX = 8;

/** Simplified AniList mark (Simple Icons–style path), inherits currentColor. */
function AniListIcon({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden
    >
      <path d="M6.361 2.943 0 21.056h4.033l1.086-3.483h6.66l1.086 3.483H17L10.639 2.943zm1.72 5.037 2.101 6.72H5.98zm7.377 8.037h2.403L22.418 2.943h-4.034z" />
    </svg>
  );
}


/** Mount Radix menu only while open. */
function ImdbIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <path d="M2.5 5.5h3.2l.9 7.1.9-7.1h3.1v13h-2.3v-9.2l-1.2 9.2H5.8L4.6 9.3v9.2H2.5v-13zm12.2 0h2.3c2.4 0 4 1.3 4 3.7v5.6c0 2.4-1.6 3.7-4 3.7h-2.3v-13zm2.3 2.1v8.8c1.1 0 1.8-.6 1.8-1.8V9.4c0-1.2-.7-1.8-1.8-1.8z" />
    </svg>
  );
}

const RowMenu = memo(function RowMenu({
  title,
  anilistQuery,
  anilistUsername,
  onEdit,
  onRemove,
  onResetSwipe,
  onAddPath,
}: {
  title: string;
  /** Prefer series title; for "?" rows pass episode title / basename */
  anilistQuery: string;
  anilistUsername?: string;
  onEdit: () => void;
  onRemove: () => void;
  onResetSwipe: () => void;
  onAddPath?: (path: string) => boolean;
}) {
  const [open, setOpen] = useState(false);
  const [anilistBusy, setAnilistBusy] = useState(false);
  const [imdbBusy, setImdbBusy] = useState(false);
  const [nextBusy, setNextBusy] = useState(false);

  const lookupQuery = () => {
    const q = (anilistQuery || title).trim();
    if (!q || q === "…" || q === "?") return null;
    return q;
  };

  const openAniList = async () => {
    const q = lookupQuery();
    if (!q || anilistBusy) return;
    setAnilistBusy(true);
    try {
      const res = await playerctlApi.anilistResolve(q);
      if (res?.url) {
        window.open(res.url, "_blank", "noopener,noreferrer");
      } else {
        toast.error("Could not open AniList");
      }
    } catch {
      const fallback = `https://anilist.co/search/anime?search=${encodeURIComponent(q)}`;
      window.open(fallback, "_blank", "noopener,noreferrer");
    } finally {
      setAnilistBusy(false);
    }
  };

  const openImdb = async () => {
    const q = lookupQuery();
    if (!q || imdbBusy) return;
    setImdbBusy(true);
    try {
      const res = await playerctlApi.imdbResolve(q);
      if (res?.url) {
        window.open(res.url, "_blank", "noopener,noreferrer");
      } else {
        toast.error("Could not open IMDb");
      }
    } catch {
      const fallback = `https://www.imdb.com/find/?q=${encodeURIComponent(q)}&s=tt`;
      window.open(fallback, "_blank", "noopener,noreferrer");
    } finally {
      setImdbBusy(false);
    }
  };

  const addNextEpisode = async () => {
    const q = lookupQuery();
    const user = (anilistUsername || "").trim();
    if (!user || !q || nextBusy || !onAddPath) return;
    setNextBusy(true);
    try {
      const res = await playerctlApi.anilistNextEpisode(user, q);
      if (res?.ok && res.name) {
        const ok = onAddPath(res.name);
        if (ok) {
          toast(
            res.episode != null
              ? `Added episode ${res.episode}`
              : "Added next episode",
          );
          setOpen(false);
        } else {
          toast.error("Could not add to playlist");
        }
      } else {
        toast.error(res?.message || "Could not find next episode");
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Next episode lookup failed");
    } finally {
      setNextBusy(false);
    }
  };

  const showNext = Boolean((anilistUsername || "").trim());

  return (
    <DropdownMenu open={open} onOpenChange={setOpen} modal={false}>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={`Options for ${title}`}
          className="inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-muted-foreground opacity-80 transition-opacity hover:bg-secondary hover:text-foreground"
          onClick={(e) => e.stopPropagation()}
          onPointerDown={(e) => {
            e.stopPropagation();
            onResetSwipe();
          }}
          onPointerUp={(e) => e.stopPropagation()}
        >
          <MoreVertical className="size-4" />
        </button>
      </DropdownMenuTrigger>
      {open ? (
        <DropdownMenuContent align="end" className="w-48">
          <DropdownMenuItem
            disabled={anilistBusy}
            onSelect={(e) => {
              e.preventDefault();
              void openAniList();
            }}
            className="gap-2"
          >
            <AniListIcon className="size-3.5 shrink-0" />
            {anilistBusy ? "AniList…" : "AniList"}
          </DropdownMenuItem>
          <DropdownMenuItem
            disabled={imdbBusy}
            onSelect={(e) => {
              e.preventDefault();
              void openImdb();
            }}
            className="gap-2"
          >
            <ImdbIcon className="size-3.5 shrink-0" />
            {imdbBusy ? "IMDb…" : "IMDb"}
          </DropdownMenuItem>
          {showNext ? (
            <DropdownMenuItem
              disabled={nextBusy}
              onSelect={(e) => {
                e.preventDefault();
                void addNextEpisode();
              }}
              className="gap-2"
            >
              <ListPlus className="size-3.5 shrink-0" />
              {nextBusy ? "Next episode…" : "Add next episode"}
            </DropdownMenuItem>
          ) : null}
          <DropdownMenuItem onSelect={onEdit} className="gap-2">
            <Pencil className="size-3.5" />
            Edit path
          </DropdownMenuItem>
          <DropdownMenuItem
            onSelect={onRemove}
            className="gap-2 text-destructive focus:text-destructive"
          >
            <Trash2 className="size-3.5" />
            Remove
          </DropdownMenuItem>
        </DropdownMenuContent>
      ) : null}
    </DropdownMenu>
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
  onAddPath,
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
  onAddPath?: (path: string) => boolean;
}) {
  const [offsetX, setOffsetX] = useState(0);
  const [swiping, setSwiping] = useState(false);
  const startRef = useRef<{ x: number; y: number; active: boolean } | null>(null);
  const axisRef = useRef<"h" | "v" | null>(null);
  const lastOffsetRef = useRef(0);
  /** Double-tap detection for play (single tap is intentionally a no-op). */
  const lastTapRef = useRef<{ id: string; t: number } | null>(null);
  /** Long-press on row body → copy parsed title (not multi-select; that is the grip). */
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
    // Long-press copies the parsed title; movement / swipe cancels.
    copyTimerRef.current = window.setTimeout(() => {
      copyTimerRef.current = null;
      copyFiredRef.current = true;
      lastTapRef.current = null;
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

    // Long-press already handled (copy) — do not play / toggle select from this up.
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
          onPlay(index);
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
    onPlay(index);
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
          "relative z-10 flex items-center gap-1 px-1 py-1.5",
          selecting && selected
            ? "bg-playing/10"
            : active && !dimmed
              ? "bg-secondary"
              : "bg-background",
        )}
      >
        <button
          type="button"
          className={cn(
            "inline-flex size-11 shrink-0 touch-none items-center justify-center rounded-lg text-muted-foreground active:bg-secondary/80",
            selecting && selected && "text-playing",
          )}
          aria-label={
            selecting
              ? "Drag selected items to reorder"
              : "Drag to reorder. Long-press to select multiple."
          }
          style={{ touchAction: "none" }}
          onPointerDown={(e) => onGripPointerDown(index, e)}
        >
          <GripVertical className="size-5" />
        </button>

        <div
          className="flex min-w-0 flex-1 touch-pan-y select-none items-center gap-1"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={() => {
            clearCopyTimer();
            resetSwipe();
          }}
          onDoubleClick={onDoubleClick}
          title={
            selecting
              ? `Tap row to toggle · Swipe left for ${leftActionLabel} · Long-press to copy title · Clear exits multi-select`
              : `Double-click to play · Swipe right to select · Swipe left for ${leftActionLabel} · Long-press to copy title · Shift+click to multi-select`
          }
        >
          <div className="min-w-0 flex-1 py-1.5 text-left">
            <div className="flex min-w-0 items-baseline gap-1.5 overflow-hidden">
              <span
                className={cn(
                  "min-w-0 truncate text-sm font-medium",
                  active ? "text-foreground" : "text-foreground/90",
                )}
                title={item.title}
              >
                {item.title}
              </span>
              {item.episodeLabel ? (
                <span className="shrink-0 font-mono text-xs font-semibold tabular-nums text-muted-foreground">
                  {item.episodeLabel}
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

          {!selecting ? (
            <RowMenu
              title={item.title}
              anilistQuery={
                (item.title === "?"
                  ? item.subtitle || item.source.split(/[/\\]/).pop() || item.title
                  : item.title
                )
                  // S1 is noise for AniList; S2+ is kept so season entries can match.
                  .replace(/\s+S0*1\s*$/i, "")
                  .trim()
              }
              onEdit={handleEdit}
              onRemove={handleRemove}
              onResetSwipe={resetSwipe}
              anilistUsername={anilistUsername}
              onAddPath={onAddPath}
            />
          ) : null}
        </div>
      </div>
    </li>
  );
});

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
  onAddPath?: (path: string) => boolean;
}) {
  const [editing, setEditing] = useState<MediaItem | null>(null);
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  /** Shared horizontal swipe offset for all selected rows while multi-selecting. */
  const [bulkSwipeOffset, setBulkSwipeOffset] = useState(0);
  const [bulkSwiping, setBulkSwiping] = useState(false);
  const onSharedSwipeOffset = useCallback((offset: number, swiping: boolean) => {
    setBulkSwipeOffset(offset);
    setBulkSwiping(swiping);
  }, []);

  const listRef = useRef<HTMLUListElement>(null);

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
  const rowTopsRef = useRef<number[]>([]);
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
  /** Measured height of the dragged block (rows + gaps), px. */
  const multiBlockHeightRef = useRef(0);

  const cacheRowMetrics = () => {
    const root = listRef.current;
    if (!root) return;
    const rows = root.querySelectorAll<HTMLElement>("[data-playlist-index]");
    const tops: number[] = [];
    let heightSum = 0;
    rows.forEach((el) => {
      const r = el.getBoundingClientRect();
      tops.push(r.top + r.height / 2);
      heightSum += r.height;
    });
    rowTopsRef.current = tops;
    if (rows.length) rowHeightRef.current = heightSum / rows.length;
  };

  const insertIndexFromY = (clientY: number) => {
    const tops = rowTopsRef.current;
    if (tops.length === 0) return 0;
    for (let i = 0; i < tops.length; i++) {
      if (clientY < tops[i]!) return i;
    }
    return tops.length;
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
        const selected = selectedIdsRef.current;
        cacheUnselectedMids(selected);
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
    let indicator = insertRef.current;
    const wasMulti = multiDragRef.current;
    const multiIds = wasMulti
      ? items.filter((i) => selectedIdsRef.current.has(i.id)).map((i) => i.id)
      : null;
    stopAutoScroll();
    dragFromRef.current = null;
    insertRef.current = null;
    multiDragRef.current = false;
    setDragFrom(null);
    clearRowShifts();
    if (overlayRef.current) overlayRef.current.style.display = "none";

    document.documentElement.style.overscrollBehavior = "";
    document.body.style.overscrollBehavior = "";
    document.body.style.touchAction = "";

    if (indicator == null) return;

    if (wasMulti && multiIds && multiIds.length > 0) {
      // `indicator` is an index among non-selected rows
      onReorderMany(multiIds, indicator);
      return;
    }

    if (from == null) return;
    let to = indicator;
    if (from < indicator) to = indicator - 1;
    if (to === from || to < 0 || to >= items.length) return;
    onReorder(from, to);
  }, [items, onReorder, onReorderMany, stopAutoScroll]);

  /**
   * Multi-drag hit-testing mids for unselected rows only.
   * Measured with transforms cleared so the open gap does not skew targets.
   */
  const multiUnselectedMidsRef = useRef<number[]>([]);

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

  const cacheUnselectedMids = (selected: Set<string>) => {
    const root = listRef.current;
    if (!root) return;
    const mids: number[] = [];
    root.querySelectorAll<HTMLElement>("[data-playlist-index]").forEach((el) => {
      const i = Number(el.dataset.playlistIndex);
      if (selected.has(items[i]?.id ?? "")) return;
      const prevT = el.style.transform;
      el.style.transform = "";
      const r = el.getBoundingClientRect();
      if (r.height > 0) mids.push(r.top + r.height / 2);
      el.style.transform = prevT;
    });
    multiUnselectedMidsRef.current = mids;
  };

  const insertAmongUnselectedFromY = (clientY: number) => {
    const mids = multiUnselectedMidsRef.current;
    for (let i = 0; i < mids.length; i++) {
      if (clientY < mids[i]!) return i;
    }
    return mids.length;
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
      multi: boolean,
    ) => {
      multiDragRef.current = multi;
      dragFromRef.current = index;
      const selected = selectedIdsRef.current;
      const clientX = "clientX" in event ? event.clientX : 0;
      const clientY = "clientY" in event ? event.clientY : 0;

      if (multi) {
        // Measure real block size while rows are still fully laid out
        multiBlockHeightRef.current = measureMultiBlockHeight(selected);
        // Hide selected (display:none → no flex gap ghosts), pack unselected, open gap
        applyMultiRowShifts(selected, 0);
        cacheUnselectedMids(selected);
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
        if (multi) {
          if (single) single.style.display = "none";
          if (multiHost) multiHost.style.display = "flex";
          fillMultiOverlay(selected);
        } else if (item) {
          if (multiHost) {
            multiHost.style.display = "none";
            multiHost.replaceChildren();
          }
          if (single) single.style.display = "flex";
          const titleEl = overlay.querySelector("[data-overlay-title]");
          const epEl = overlay.querySelector("[data-overlay-ep]");
          if (titleEl) titleEl.textContent = item.title;
          if (epEl) epEl.textContent = item.episodeLabel ?? "";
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
          beginDrag(index, e, inSelectMode && grippedSelected);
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
            applyMultiRowShifts(selectedIdsRef.current, next);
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
    [items, selecting, enterSelect, beginDrag, endDrag, toggleSelect, ensureAutoScroll],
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

  return (
    <>
      <ul ref={listRef} className="flex select-none flex-col gap-0.5 [overflow-anchor:none]">
        {items.map((item, index) => (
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
            onRemove={onRemove}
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
            onAddPath={onAddPath}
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
        ))}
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

      {editing ? (
        <EditPathDialog
          item={editing}
          onClose={() => setEditing(null)}
          onSave={(next) => onUpdateItem(editing.id, next)}
        />
      ) : null}
    </>
  );
});
