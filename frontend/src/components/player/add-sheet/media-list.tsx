import { useRef, type ReactNode } from "react";
import { Check, Film, Folder, FolderOpen, Loader2 } from "lucide-react";
import { MediaLinksMenu } from "@/components/player/media-links-menu";
import { copyToClipboard } from "@/lib/player/feedback";
import { lookupQueryFromFilename } from "@/lib/player/lookup-query";
import type { PathAdd } from "@/lib/player/playlist-edits";
import { cn } from "@/lib/utils";

const COPY_HOLD_MS = 480;
const COPY_MOVE_CANCEL_PX = 10;

/**
 * QtWebEngine (qutebrowser) paints sticky+blur unreliably on long lists.
 * Mobile and Chromium/Firefox get sticky checkbox/menu; Qt still gets full
 * horizontal list scroll, just without position:sticky.
 */
const STICKY_CHROME =
  typeof navigator === "undefined" ||
  !/QtWebEngine|qutebrowser|\bQt\/\d/i.test(navigator.userAgent);

/** A folder listing or search result, or why there is none to show. */
export function MediaList({
  loadingLabel,
  error,
  emptyLabel,
  empty,
  notes = [],
  children,
}: {
  /** Shown with a spinner instead of the list while set. */
  loadingLabel: string | null;
  error: string | null;
  emptyLabel: string;
  empty: boolean;
  /** Shown below the list, and below the empty label too, but not with an error. */
  notes?: string[];
  children: ReactNode;
}) {
  if (loadingLabel) {
    return (
      <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" />
        {loadingLabel}
      </div>
    );
  }
  if (error) {
    return <p className="px-2 py-6 text-center text-xs text-muted-foreground">{error}</p>;
  }
  const noteItems = notes.map((note) => (
    <li key={note} className="px-2 py-2 text-center text-[10px] text-muted-foreground">
      {note}
    </li>
  ));
  if (empty) {
    return (
      <>
        <p className="px-2 py-6 text-center text-xs text-muted-foreground">{emptyLabel}</p>
        {noteItems.length > 0 ? <ul className="flex flex-col gap-0.5">{noteItems}</ul> : null}
      </>
    );
  }
  return (
    <ul className="flex min-w-max flex-col gap-0.5">
      {children}
      {noteItems}
    </ul>
  );
}

export function MediaDirRow({ name, onOpen }: { name: string; onOpen: () => void }) {
  return (
    <li className="flex min-w-max select-none">
      <button
        type="button"
        onClick={onOpen}
        className="flex shrink-0 items-center gap-3 px-2 py-2.5 text-left hover:bg-secondary"
      >
        <Folder className="size-4 shrink-0 text-muted-foreground" />
        <span className="whitespace-nowrap text-sm">{name}</span>
        <FolderOpen className="size-3.5 shrink-0 text-muted-foreground opacity-50" />
      </button>
    </li>
  );
}

/**
 * Full filenames always horizontal-scroll with the list (min-w-max rows).
 * Sticky checkbox/menu only when not QtWebEngine — avoids qutebrowser flicker.
 * Long-press the name to copy it.
 */
export function MediaFileRow({
  name,
  sub,
  selected,
  onToggle,
  anilistUsername,
  onAddPath,
}: {
  name: string;
  sub?: string;
  selected: boolean;
  onToggle: () => void;
  anilistUsername: string;
  onAddPath: (path: string) => PathAdd;
}) {
  const copyTimerRef = useRef<number | null>(null);
  const copyStartRef = useRef<{ x: number; y: number } | null>(null);

  const clearCopyTimer = () => {
    if (copyTimerRef.current != null) {
      window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = null;
    }
    copyStartRef.current = null;
  };

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    clearCopyTimer();
    copyStartRef.current = { x: e.clientX, y: e.clientY };
    copyTimerRef.current = window.setTimeout(() => {
      copyTimerRef.current = null;
      copyStartRef.current = null;
      void copyToClipboard(name);
    }, COPY_HOLD_MS);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const start = copyStartRef.current;
    if (!start || copyTimerRef.current == null) return;
    if (
      Math.abs(e.clientX - start.x) > COPY_MOVE_CANCEL_PX ||
      Math.abs(e.clientY - start.y) > COPY_MOVE_CANCEL_PX
    ) {
      clearCopyTimer();
    }
  };

  return (
    <li className={cn("flex min-w-max items-stretch select-none", selected && "bg-playing/10")}>
      <button
        type="button"
        onClick={onToggle}
        className={cn(
          "inline-flex w-10 shrink-0 items-center justify-center border-r border-border/40 bg-background",
          STICKY_CHROME && "sticky left-0 z-[2]",
          selected && "bg-playing/15",
        )}
        aria-label={selected ? `Deselect ${name}` : `Select ${name}`}
      >
        <span
          className={cn(
            "inline-flex size-5 items-center justify-center rounded border",
            selected
              ? "border-playing bg-playing text-primary-foreground"
              : "border-border text-transparent",
          )}
          aria-hidden
        >
          <Check className="size-3.5" />
        </span>
      </button>

      <button
        type="button"
        onClick={onToggle}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={clearCopyTimer}
        onPointerCancel={clearCopyTimer}
        onPointerLeave={clearCopyTimer}
        className="flex shrink-0 items-center gap-2 px-2 py-2.5 text-left hover:bg-secondary/60"
      >
        <Film className="size-4 shrink-0 text-muted-foreground" />
        <span className="shrink-0">
          <span className="block whitespace-nowrap font-mono text-sm">{name}</span>
          {sub ? (
            <span className="block whitespace-nowrap text-[10px] text-muted-foreground">{sub}</span>
          ) : null}
        </span>
      </button>

      <div
        className={cn(
          "flex shrink-0 items-center border-l border-border/40 bg-background",
          STICKY_CHROME && "sticky right-0 z-[2]",
          selected && "bg-playing/15",
        )}
        onClick={(e) => e.stopPropagation()}
        onPointerDown={(e) => e.stopPropagation()}
      >
        <MediaLinksMenu
          label={name}
          anilistSource={name}
          imdbQuery={lookupQueryFromFilename(name)}
          anilistUsername={anilistUsername}
          onAddPath={onAddPath}
          addsAtEnd
          triggerClassName="inline-flex size-10 items-center justify-center text-muted-foreground hover:bg-secondary hover:text-foreground"
        />
      </div>
    </li>
  );
}
