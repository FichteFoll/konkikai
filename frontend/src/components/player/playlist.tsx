import {
  memo,
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { GripVertical, ListEnd, ListPlus, MoreVertical, Pencil, Trash2 } from "lucide-react";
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
function RowMenu({
  title,
  anilistQuery,
  onEdit,
  onRemove,
  onResetSwipe,
}: {
  title: string;
  /** Prefer series title; for "?" rows pass episode title / basename */
  anilistQuery: string;
  onEdit: () => void;
  onRemove: () => void;
  onResetSwipe: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [anilistBusy, setAnilistBusy] = useState(false);

  const openAniList = async () => {
    const q = (anilistQuery || title).trim();
    if (!q || q === "…" || q === "?" || anilistBusy) return;
    // Skip obvious non-anime URL rows (YouTube etc.) — still allow search if user wants
    setAnilistBusy(true);
    try {
      const res = await playerctlApi.anilistResolve(q);
      if (res?.url) {
        window.open(res.url, "_blank", "noopener,noreferrer");
      } else {
        toast.error("Could not open AniList");
      }
    } catch {
      // Offline / backend down — fall back to search page so the action still works
      const fallback = `https://anilist.co/search/anime?search=${encodeURIComponent(q)}`;
      window.open(fallback, "_blank", "noopener,noreferrer");
    } finally {
      setAnilistBusy(false);
    }
  };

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
}

const PlaylistRow = memo(function PlaylistRow({
  item,
  index,
  active,
  playing,
  dimmed,
  onPlay,
  onRemove,
  onEdit,
  onPlayNext,
  onMoveToEnd,
  onGripPointerDown,
}: {
  item: MediaItem;
  index: number;
  active: boolean;
  playing: boolean;
  dimmed?: boolean;
  onPlay: (index: number) => void;
  onRemove: (id: string) => void;
  onEdit: (item: MediaItem) => void;
  onPlayNext: (id: string) => void;
  onMoveToEnd: (id: string) => void;
  onGripPointerDown: (index: number, event: ReactPointerEvent<HTMLButtonElement>) => void;
}) {
  const [offsetX, setOffsetX] = useState(0);
  const [swiping, setSwiping] = useState(false);
  const startRef = useRef<{ x: number; y: number; active: boolean } | null>(null);
  const axisRef = useRef<"h" | "v" | null>(null);

  const resetSwipe = () => {
    setOffsetX(0);
    setSwiping(false);
    startRef.current = null;
    axisRef.current = null;
  };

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
  };

  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const start = startRef.current;
    if (!start?.active) return;
    const dx = event.clientX - start.x;
    const dy = event.clientY - start.y;

    if (!axisRef.current) {
      if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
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
    setOffsetX(Math.max(-140, Math.min(140, dx)));
  };

  const onPointerUp = (event: ReactPointerEvent<HTMLDivElement>) => {
    const start = startRef.current;
    if (!start?.active) {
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
      if (offsetX <= -SWIPE_THRESHOLD) {
        onPlayNext(item.id);
        if (typeof navigator !== "undefined" && "vibrate" in navigator) navigator.vibrate(12);
      } else if (offsetX >= SWIPE_THRESHOLD) {
        onMoveToEnd(item.id);
        if (typeof navigator !== "undefined" && "vibrate" in navigator) navigator.vibrate(12);
      }
    } else if (
      !fromChrome &&
      axisRef.current === null &&
      Math.abs(event.clientX - start.x) < 6 &&
      Math.abs(event.clientY - start.y) < 6
    ) {
      onPlay(index);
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

  const sheetStyle: CSSProperties = {
    transform: offsetX ? `translate3d(${offsetX}px, 0, 0)` : undefined,
    transition: swiping ? undefined : "transform 160ms ease",
  };

  const showPlayNext = offsetX < -24;
  const showMoveEnd = offsetX > 24;
  const meta = item.subtitle || item.artist || item.year || "";
  const dur = item.duration > 0 ? formatTime(item.duration) : "";
  const sub = [meta, dur].filter(Boolean).join(" · ");

  return (
    <li
      data-playlist-index={index}
      className={cn("group relative overflow-hidden rounded-xl", dimmed && "opacity-40")}
    >
      <div
        className="pointer-events-none absolute inset-y-0 left-0 flex w-16 flex-col items-center justify-center gap-0.5 bg-secondary/80 text-muted-foreground"
        aria-hidden
        style={{ opacity: showMoveEnd ? Math.min(1, offsetX / SWIPE_THRESHOLD) : 0 }}
      >
        <ListEnd className="size-4" />
        <span className="text-[9px] font-semibold tracking-wide uppercase">Last</span>
      </div>
      <div
        className="pointer-events-none absolute inset-y-0 right-0 flex w-16 flex-col items-center justify-center gap-0.5 bg-playing/15 text-playing"
        aria-hidden
        style={{ opacity: showPlayNext ? Math.min(1, -offsetX / SWIPE_THRESHOLD) : 0 }}
      >
        <ListPlus className="size-4" />
        <span className="text-[9px] font-semibold tracking-wide uppercase">Next</span>
      </div>

      <div
        style={sheetStyle}
        className={cn(
          "relative z-10 flex items-center gap-1 px-1 py-1.5",
          active && !dimmed ? "bg-secondary" : "bg-background",
        )}
      >
        <button
          type="button"
          className="inline-flex size-11 shrink-0 touch-none items-center justify-center rounded-lg text-muted-foreground active:bg-secondary/80"
          aria-label="Drag to reorder"
          style={{ touchAction: "none" }}
          onPointerDown={(e) => onGripPointerDown(index, e)}
        >
          <GripVertical className="size-5" />
        </button>

        <div
          className="flex min-w-0 flex-1 touch-pan-y items-center gap-1"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={resetSwipe}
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

          <RowMenu
            title={item.title}
            anilistQuery={
              item.title === "?"
                ? (item.subtitle || item.source.split(/[/\\]/).pop() || item.title)
                : item.title
            }
            onEdit={() => onEdit(item)}
            onRemove={() => onRemove(item.id)}
            onResetSwipe={resetSwipe}
          />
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
    <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center">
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
        className="relative z-10 w-full max-w-lg rounded-t-2xl border border-border bg-background p-4 shadow-xl sm:rounded-2xl"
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
          className="mt-3 w-full resize-y rounded-xl border border-border bg-secondary/40 px-3 py-2 font-mono text-sm outline-none focus:ring-2 focus:ring-playing/40"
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
  onUpdateItem,
}: {
  items: MediaItem[];
  currentId: string | null;
  playing: boolean;
  onPlay: (index: number) => void;
  onRemove: (id: string) => void;
  onReorder: (from: number, to: number) => void;
  onPlayNext: (id: string) => void;
  onMoveToEnd: (id: string) => void;
  onUpdateItem: (id: string, nextRaw: string) => void;
}) {
  const [editing, setEditing] = useState<MediaItem | null>(null);
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  const [insertIndex, setInsertIndex] = useState<number | null>(null);

  const listRef = useRef<HTMLUListElement>(null);
  const overlayRef = useRef<HTMLDivElement>(null);
  const dragFromRef = useRef<number | null>(null);
  const insertRef = useRef<number | null>(null);
  const rowTopsRef = useRef<number[]>([]);
  const rowHeightRef = useRef(52);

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
    });
  };

  const endDrag = useCallback(() => {
    const from = dragFromRef.current;
    let indicator = insertRef.current;
    dragFromRef.current = null;
    insertRef.current = null;
    setDragFrom(null);
    setInsertIndex(null);
    clearRowShifts();
    if (overlayRef.current) overlayRef.current.style.display = "none";

    document.documentElement.style.overscrollBehavior = "";
    document.body.style.overflow = "";
    document.body.style.touchAction = "";

    if (from == null || indicator == null) return;
    let to = indicator;
    if (from < indicator) to = indicator - 1;
    if (to === from || to < 0 || to >= items.length) return;
    onReorder(from, to);
  }, [items.length, onReorder]);

  const onGripPointerDown = useCallback(
    (index: number, event: ReactPointerEvent<HTMLButtonElement>) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();

      dragFromRef.current = index;
      insertRef.current = index;
      setDragFrom(index);
      setInsertIndex(index);
      cacheRowMetrics();
      applyRowShifts(index, index);

      document.documentElement.style.overscrollBehavior = "none";
      document.body.style.overflow = "hidden";
      document.body.style.touchAction = "none";

      const overlay = overlayRef.current;
      const item = items[index];
      if (overlay && item) {
        overlay.style.display = "flex";
        overlay.style.transform = `translate3d(${event.clientX + 8}px, ${event.clientY - 20}px, 0)`;
        const titleEl = overlay.querySelector("[data-overlay-title]");
        const epEl = overlay.querySelector("[data-overlay-ep]");
        if (titleEl) titleEl.textContent = item.title;
        if (epEl) epEl.textContent = item.episodeLabel ?? "";
      }

      const pointerId = event.pointerId;
      const target = event.currentTarget;
      try {
        target.setPointerCapture(pointerId);
      } catch {
        /* ignore */
      }

      const onMove = (e: PointerEvent) => {
        if (overlayRef.current) {
          overlayRef.current.style.transform = `translate3d(${e.clientX + 8}px, ${e.clientY - 20}px, 0)`;
        }
        // Auto-scroll list container near viewport edges; re-measure without transforms
        if (e.clientY < 72 || e.clientY > window.innerHeight - 72) {
          const scroller = listRef.current?.closest(".overflow-y-auto") as HTMLElement | null;
          if (scroller) {
            scroller.scrollTop += e.clientY < 72 ? -14 : 14;
            const from = dragFromRef.current;
            const ins = insertRef.current ?? from ?? 0;
            clearRowShifts();
            cacheRowMetrics();
            if (from != null) applyRowShifts(from, ins);
          }
        }
        const next = insertIndexFromY(e.clientY);
        if (next !== insertRef.current) {
          insertRef.current = next;
          setInsertIndex(next);
          const from = dragFromRef.current;
          if (from != null) applyRowShifts(from, next);
        }
      };

      const onUp = () => {
        target.releasePointerCapture(pointerId);
        target.removeEventListener("pointermove", onMove);
        target.removeEventListener("pointerup", onUp);
        target.removeEventListener("pointercancel", onUp);
        endDrag();
      };

      target.addEventListener("pointermove", onMove);
      target.addEventListener("pointerup", onUp);
      target.addEventListener("pointercancel", onUp);

      if (typeof navigator !== "undefined" && "vibrate" in navigator) navigator.vibrate(8);
    },
    [items, endDrag],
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
      <ul ref={listRef} className="flex flex-col gap-0.5">
        {items.map((item, index) => (
          <PlaylistRow
            key={item.id}
            item={item}
            index={index}
            active={item.id === currentId}
            playing={playing}
            dimmed={dragFrom === index}
            onPlay={onPlay}
            onRemove={onRemove}
            onEdit={setEditing}
            onPlayNext={onPlayNext}
            onMoveToEnd={onMoveToEnd}
            onGripPointerDown={onGripPointerDown}
          />
        ))}
      </ul>

      {/* Drag ghost — positioned via transform only, no React re-renders on move */}
      <div
        ref={overlayRef}
        className="pointer-events-none fixed top-0 left-0 z-[100] hidden max-w-sm items-center gap-2 rounded-xl border border-border bg-background px-3 py-2.5 shadow-lg will-change-transform"
        style={{ transform: "translate3d(-9999px,-9999px,0)" }}
        aria-hidden
      >
        <GripVertical className="size-5 shrink-0 text-muted-foreground" />
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 items-baseline gap-1.5">
            <span data-overlay-title className="min-w-0 truncate text-sm font-medium" />
            <span
              data-overlay-ep
              className="shrink-0 font-mono text-xs font-semibold text-muted-foreground"
            />
          </div>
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
