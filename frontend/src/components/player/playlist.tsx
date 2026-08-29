import { memo, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import {
  DndContext,
  closestCenter,
  KeyboardSensor,
  PointerSensor,
  TouchSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical, ListEnd, ListPlus, MoreVertical, Pencil, Trash2 } from "lucide-react";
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


/** Mount Radix menu only while open — avoids per-row provider cost on every parent render. */
function RowMenu({
  title,
  onEdit,
  onRemove,
  onResetSwipe,
}: {
  title: string;
  onEdit: () => void;
  onRemove: () => void;
  onResetSwipe: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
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
        <DropdownMenuContent align="end" className="w-44">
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

const SortableRow = memo(function SortableRow({
  item,
  index,
  active,
  playing,
  onPlay,
  onRemove,
  onEdit,
  onPlayNext,
  onMoveToEnd,
}: {
  item: MediaItem;
  index: number;
  active: boolean;
  playing: boolean;
  onPlay: (index: number) => void;
  onRemove: (id: string) => void;
  onEdit: (item: MediaItem) => void;
  onPlayNext: (id: string) => void;
  onMoveToEnd: (id: string) => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: item.id,
  });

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
    // Never start a play/swipe gesture from chrome (menu, grip lives outside this div)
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

  const outerStyle = {
    transform: CSS.Transform.toString(transform),
    transition: swiping ? undefined : transition,
  };

  const sheetStyle = {
    transform: offsetX ? `translate3d(${offsetX}px, 0, 0)` : undefined,
    transition: swiping ? undefined : "transform 160ms ease",
  };

  const showPlayNext = offsetX < -24;
  const showMoveEnd = offsetX > 24;

  // Prefer domain / episode·year (parseMediaInput). Year alone is fallback only.
  const meta = item.subtitle || item.artist || item.year || "";
  const dur = item.duration > 0 ? formatTime(item.duration) : "";
  const sub = [meta, dur].filter(Boolean).join(" · ");

  return (
    <li
      ref={setNodeRef}
      style={outerStyle}
      className={cn(
        "group relative overflow-hidden rounded-xl",
        isDragging && "z-10 opacity-95 shadow-lg",
      )}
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
          active && !isDragging ? "bg-secondary" : "bg-background",
          isDragging && "bg-surface",
        )}
      >
        <button
          type="button"
          className="inline-flex size-11 shrink-0 touch-none items-center justify-center rounded-lg text-muted-foreground active:bg-secondary/80"
          aria-label="Drag to reorder"
          style={{ touchAction: "none" }}
          {...attributes}
          {...listeners}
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
              {/* Title shrinks/truncates; EP stays immediately after it (not row-right). */}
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
          spellCheck={false}
        />
        <div className="mt-3 flex justify-end gap-2">
          <button
            type="button"
            className="rounded-full px-4 py-2 text-sm text-muted-foreground hover:bg-secondary"
            onClick={onClose}
          >
            Cancel
          </button>
          <button
            type="button"
            className="rounded-full bg-foreground px-4 py-2 text-sm font-medium text-background"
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
  const [activeId, setActiveId] = useState<string | null>(null);
  const [dndReady, setDndReady] = useState(false);
  const [editing, setEditing] = useState<MediaItem | null>(null);
  const ids = useMemo(() => items.map((item) => item.id), [items]);

  const sensors = useSensors(
    useSensor(PointerSensor, {
      activationConstraint: { distance: 6 },
    }),
    useSensor(TouchSensor, {
      activationConstraint: { delay: 180, tolerance: 8 },
    }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  useEffect(() => {
    setDndReady(true);
  }, []);

  const onDragEnd = (event: DragEndEvent) => {
    setActiveId(null);
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const from = items.findIndex((item) => item.id === active.id);
    const to = items.findIndex((item) => item.id === over.id);
    if (from < 0 || to < 0) return;
    onReorder(from, to);
  };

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

  const list = (
    <ul className="flex flex-col gap-0.5">
      {items.map((item, index) => (
        <SortableRow
          key={item.id}
          item={item}
          index={index}
          active={item.id === currentId}
          playing={playing}
          onPlay={onPlay}
          onRemove={onRemove}
          onEdit={setEditing}
          onPlayNext={onPlayNext}
          onMoveToEnd={onMoveToEnd}
        />
      ))}
    </ul>
  );

  return (
    <>
      {dndReady ? (
        <DndContext
          sensors={sensors}
          collisionDetection={closestCenter}
          onDragStart={(event) => setActiveId(String(event.active.id))}
          onDragEnd={onDragEnd}
          onDragCancel={() => setActiveId(null)}
        >
          <SortableContext items={ids} strategy={verticalListSortingStrategy}>
            {list}
          </SortableContext>
          {activeId ? <span className="sr-only">Dragging playlist item</span> : null}
        </DndContext>
      ) : (
        list
      )}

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
