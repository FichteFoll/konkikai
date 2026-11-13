import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { GripVertical, Pause, Play, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { playerctlApi } from "@/lib/player/api";
import { dropIndex, type DownloadItem, type DownloadStatus } from "@/lib/player/downloads";
import { formatFileSize } from "@/lib/player/format";

type ActionResult = { ok: true } | { ok: false; error: string };

type RowAction = {
  label: string;
  icon: typeof Pause;
  run: (path: string) => Promise<ActionResult>;
};

const PAUSE: RowAction = {
  label: "Pause download",
  icon: Pause,
  run: playerctlApi.ftpPauseDownload,
};
const HOLD: RowAction = { label: "Hold in queue", icon: Pause, run: playerctlApi.ftpPauseDownload };
const RESUME: RowAction = {
  label: "Resume download",
  icon: Play,
  run: playerctlApi.ftpResumeDownload,
};
const ABORT: RowAction = { label: "Abort download", icon: X, run: playerctlApi.ftpCancelDownload };
const REMOVE: RowAction = {
  label: "Remove from queue",
  icon: X,
  run: playerctlApi.ftpCancelDownload,
};
const ABORT_PAUSED: RowAction = {
  label: "Abort and delete partial file",
  icon: X,
  run: playerctlApi.ftpCancelDownload,
};

const ROW_ACTIONS: Partial<Record<DownloadStatus, RowAction[]>> = {
  downloading: [PAUSE, ABORT],
  queued: [HOLD, REMOVE],
  paused: [RESUME, ABORT_PAUSED],
};

function percent(item: DownloadItem): number | null {
  if (item.total === null || item.total <= 0) return null;
  return Math.min(100, Math.floor((item.bytes / item.total) * 100));
}

function statusLine(item: DownloadItem): string {
  const pct = percent(item);
  if (item.status === "downloading") {
    if (pct === null || item.total === null) return formatFileSize(item.bytes);
    return `${formatFileSize(item.bytes)} / ${formatFileSize(item.total)} - ${pct}%`;
  }
  if (item.status === "paused") {
    if (pct !== null) return `Paused - ${pct}%`;
    return item.bytes > 0 ? `Paused - ${formatFileSize(item.bytes)}` : "Paused";
  }
  const queued = item.total === null ? "Queued" : `Queued - ${formatFileSize(item.total)}`;
  if (item.bytes <= 0) return queued;
  return `${queued} - ${pct !== null ? `${pct}%` : formatFileSize(item.bytes)} downloaded`;
}

/** Clicked actions by `pendingKey`, with the row's status at the time of the click. */
type PendingActions = ReadonlyMap<string, { path: string; status: DownloadStatus }>;

function pendingKey(path: string, action: RowAction): string {
  return `${action.label}\n${path}`;
}

function pruneSettled(pending: PendingActions, items: DownloadItem[]): PendingActions {
  const statuses = new Map(items.map((item) => [item.path, item.status]));
  const kept = [...pending].filter(([, { path, status }]) => statuses.get(path) === status);
  return kept.length === pending.size ? pending : new Map(kept);
}

type Drag = {
  path: string;
  pointerId: number;
  startY: number;
  row: HTMLElement;
  grip: HTMLElement;
  onKeyDown: (event: KeyboardEvent) => void;
};

function releaseDrag(drag: Drag) {
  drag.row.style.transform = "";
  drag.row.style.zIndex = "";
  if (drag.grip.hasPointerCapture(drag.pointerId)) drag.grip.releasePointerCapture(drag.pointerId);
  window.removeEventListener("keydown", drag.onKeyDown, true);
}

/** The pending downloads in priority order; rows are reordered by dragging their grip. */
export function DownloadQueue({ items }: { items: DownloadItem[] }) {
  const listRef = useRef<HTMLUListElement>(null);
  const dragRef = useRef<Drag | null>(null);

  // A pause or abort leaves the row `downloading` until curl is dead (up to ~15 s),
  // so its buttons stay disabled until the next payload shows another status.
  const [pending, setPending] = useState<PendingActions>(() => new Map());
  const [pendingFor, setPendingFor] = useState(items);
  if (pendingFor !== items) {
    setPendingFor(items);
    setPending(pruneSettled(pending, items));
  }

  const endDrag = () => {
    const drag = dragRef.current;
    dragRef.current = null;
    if (drag) releaseDrag(drag);
  };

  // The dragged row unmounts when its download finishes or is aborted from another tab;
  // its grip then takes the pointer capture and its handlers along.
  useEffect(() => {
    const drag = dragRef.current;
    if (drag && !items.some((item) => item.path === drag.path)) endDrag();
  });

  useEffect(
    () => () => {
      if (dragRef.current) releaseDrag(dragRef.current);
    },
    [],
  );

  const onGripDown = (event: ReactPointerEvent<HTMLElement>, path: string) => {
    if (event.button !== 0 || dragRef.current) return;
    const row = event.currentTarget.closest<HTMLElement>("[data-download-row]");
    if (!row) return;
    event.preventDefault();
    const grip = event.currentTarget;
    grip.setPointerCapture(event.pointerId);
    // Capture phase on window runs before the popover's own Escape handler on the document,
    // so Escape ends only the drag instead of closing the popup.
    const onKeyDown = (keyEvent: KeyboardEvent) => {
      if (keyEvent.key !== "Escape") return;
      keyEvent.stopPropagation();
      keyEvent.preventDefault();
      endDrag();
    };
    window.addEventListener("keydown", onKeyDown, true);
    row.style.zIndex = "1";
    dragRef.current = {
      path,
      pointerId: event.pointerId,
      startY: event.clientY,
      row,
      grip,
      onKeyDown,
    };
  };

  const onGripMove = (event: ReactPointerEvent<HTMLElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    drag.row.style.transform = `translateY(${event.clientY - drag.startY}px)`;
  };

  const onGripUp = (event: ReactPointerEvent<HTMLElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    endDrag();
    const index = items.findIndex((item) => item.path === drag.path);
    const list = listRef.current;
    if (index < 0 || !list) return;
    const midpoints = [...list.querySelectorAll<HTMLElement>("[data-download-row]")]
      .filter((row) => row !== drag.row)
      .map((row) => {
        const rect = row.getBoundingClientRect();
        return rect.top + rect.height / 2;
      });
    const target = dropIndex(midpoints, event.clientY);
    if (target === index) return;
    void report("move", playerctlApi.ftpMoveDownload(drag.path, target));
  };

  const runAction = (item: DownloadItem, action: RowAction) => {
    const key = pendingKey(item.path, action);
    setPending((current) => new Map(current).set(key, { path: item.path, status: item.status }));
    void report(action.label, action.run(item.path)).then((ok) => {
      if (ok) return;
      setPending((current) => {
        const next = new Map(current);
        next.delete(key);
        return next;
      });
    });
  };

  return (
    <ul ref={listRef} className="flex flex-col gap-1">
      {items.map((item) => {
        const pct = percent(item);
        const isPending = (action: RowAction) =>
          pending.get(pendingKey(item.path, action))?.status === item.status;
        return (
          <li
            key={item.path}
            data-download-row
            className="relative flex items-center gap-1.5 rounded-lg bg-popover py-1.5 pr-1"
          >
            <button
              type="button"
              aria-label="Drag to reorder"
              className="flex h-9 w-6 shrink-0 cursor-grab touch-none items-center justify-center rounded-md text-muted-foreground active:cursor-grabbing"
              onPointerDown={(event) => onGripDown(event, item.path)}
              onPointerMove={onGripMove}
              onPointerUp={onGripUp}
              onPointerCancel={endDrag}
              onLostPointerCapture={endDrag}
            >
              <GripVertical className="size-4" />
            </button>
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <p className="truncate text-sm" title={item.name}>
                {item.name}
              </p>
              {item.status === "downloading" ? (
                <div className="h-1 overflow-hidden rounded-full bg-secondary">
                  <div
                    className="h-full rounded-full bg-primary transition-[width] duration-500"
                    style={{ width: `${pct ?? 0}%` }}
                  />
                </div>
              ) : null}
              <p className="truncate text-xs text-muted-foreground">{statusLine(item)}</p>
            </div>
            {(ROW_ACTIONS[item.status] ?? []).map((action) => (
              <Button
                key={action.label}
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label={action.label}
                title={action.label}
                disabled={isPending(action)}
                onClick={() => runAction(item, action)}
              >
                <action.icon className="size-4" />
              </Button>
            ))}
          </li>
        );
      })}
    </ul>
  );
}

async function report(label: string, request: Promise<ActionResult>): Promise<boolean> {
  try {
    const result = await request;
    if (result.ok) return true;
    toast.error(`Could not ${label.toLowerCase()}`, { description: result.error });
  } catch (err) {
    toast.error(`Could not ${label.toLowerCase()}`, {
      description: err instanceof Error ? err.message : String(err),
    });
  }
  return false;
}
