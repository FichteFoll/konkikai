import { useEffect, useId, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { verticalSwipe } from "@/lib/player/vertical-swipe";
import { useEscapeKey } from "@/lib/use-escape-key";
import { useHistoryLayer } from "@/lib/use-history-layer";
import { cn } from "@/lib/utils";

/** Matches the panel's `duration-200` transition. */
const SLIDE_MS = 200;

type Gesture = { x: number; y: number; time: number };

/**
 * Full-screen now-playing view of narrow remote clients, covering the transport bar.
 * Stays mounted while closed, so that the history layer sees `open` change,
 * and keeps its panel mounted until it has slid out.
 */
export function NowPlayingSheet({
  open,
  pull,
  onClose,
  onMenuSlot,
  children,
}: {
  open: boolean;
  /** Distance in px the user drags the closed sheet up from the bottom, while doing so. */
  pull: number | null;
  onClose: () => void;
  /** Receives the element the current item's menu is portaled into. */
  onMenuSlot: (el: HTMLElement | null) => void;
  children: ReactNode;
}) {
  useEscapeKey(onClose, open);
  useHistoryLayer(open, onClose);

  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prev;
    };
  }, [open]);

  const active = open || pull != null;
  const [mounted, setMounted] = useState(active);
  if (active && !mounted) setMounted(true);

  useEffect(() => {
    if (active) return;
    const id = window.setTimeout(() => setMounted(false), SLIDE_MS);
    return () => window.clearTimeout(id);
  }, [active]);

  if (!mounted) return null;

  return (
    <SheetPanel open={open} pull={pull} onClose={onClose} onMenuSlot={onMenuSlot}>
      {children}
    </SheetPanel>
  );
}

function SheetPanel({
  open,
  pull,
  onClose,
  onMenuSlot,
  children,
}: {
  open: boolean;
  pull: number | null;
  onClose: () => void;
  onMenuSlot: (el: HTMLElement | null) => void;
  children: ReactNode;
}) {
  const [entered, setEntered] = useState(false);
  /** Distance in px the open sheet is dragged down by its top bar. */
  const [drag, setDrag] = useState<number | null>(null);
  const gesture = useRef<Gesture | null>(null);
  const titleId = useId();

  useEffect(() => {
    const id = requestAnimationFrame(() => setEntered(true));
    return () => cancelAnimationFrame(id);
  }, []);

  const following = pull != null || drag != null;
  let transform = "translateY(100%)";
  if (pull != null) transform = `translateY(calc(100% - ${pull}px))`;
  else if (open && drag != null) transform = `translateY(${drag}px)`;
  else if (open && entered) transform = "translateY(0)";

  const endDrag = () => {
    gesture.current = null;
    setDrag(null);
  };

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    const target = e.target as Element;
    // Buttons keep their own taps; portaled content (the item menu) is not part of the bar.
    if (!e.isPrimary || !e.currentTarget.contains(target) || target.closest("button")) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    gesture.current = { x: e.clientX, y: e.clientY, time: e.timeStamp };
  };

  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const start = gesture.current;
    if (!start) return;
    setDrag(Math.max(0, e.clientY - start.y));
  };

  const onPointerUp = (e: PointerEvent<HTMLDivElement>) => {
    const start = gesture.current;
    endDrag();
    if (!start) return;
    const swipe = verticalSwipe(e.clientX - start.x, e.clientY - start.y, e.timeStamp - start.time);
    if (swipe === "down") onClose();
  };

  return (
    <div
      role="region"
      aria-labelledby={titleId}
      className={cn(
        "fixed inset-0 z-[55] flex flex-col bg-background",
        !following && "transition-transform duration-200 ease-out",
      )}
      style={{ transform }}
    >
      <div
        className="relative grid shrink-0 touch-none grid-cols-[1fr_auto_1fr] items-center gap-3 px-4 pt-safe pb-2"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={endDrag}
      >
        <span
          aria-hidden="true"
          className="absolute top-1.5 left-1/2 h-1 w-10 -translate-x-1/2 rounded-full bg-muted-foreground/30"
        />
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Collapse now playing"
          className="justify-self-start"
          onClick={onClose}
        >
          <ChevronDown className="size-5" />
        </Button>
        <h2
          id={titleId}
          className="text-xs font-medium tracking-[0.16em] whitespace-nowrap text-muted-foreground uppercase"
        >
          Now playing
        </h2>
        <div ref={onMenuSlot} className="justify-self-end" />
      </div>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain px-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
        {children}
      </div>
    </div>
  );
}
