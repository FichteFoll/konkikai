import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent,
  type ReactNode,
} from "react";
import { centerCurrentRow } from "@/components/player/playlist/use-follow-current-row";
import { verticalSwipe } from "@/lib/player/vertical-swipe";
import { cn } from "@/lib/utils";

/** Matches the sheet's `duration-200` transition. */
const SLIDE_MS = 200;

type Gesture = { x: number; y: number; time: number };

/**
 * Full-screen playlist of narrow remote clients; it is the playlist's scroll container.
 * Stays mounted while closed, off-screen, inert and hidden, so that the current item's menu
 * the playlist portals into the now-playing page keeps working.
 * Escape, the back button and the scroll lock are handled by the caller,
 * since this component unmounts when the layout widens.
 */
export function PlaylistSheet({
  open,
  onClose,
  children,
}: {
  open: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const sectionRef = useRef<HTMLElement>(null);
  /** Whether the closed sheet has finished sliding out (or was mounted closed). */
  const [slidOut, setSlidOut] = useState(!open);
  if (open && slidOut) setSlidOut(false);
  /** Distance in px the open sheet is dragged down by its header. */
  const [drag, setDrag] = useState<number | null>(null);
  const gesture = useRef<Gesture | null>(null);

  useEffect(() => {
    if (open) return;
    const id = window.setTimeout(() => setSlidOut(true), SLIDE_MS);
    return () => window.clearTimeout(id);
  }, [open]);

  // Before the slide-in frame, so that the current row is centered once the sheet shows.
  useLayoutEffect(() => {
    const section = sectionRef.current;
    if (open && section) centerCurrentRow(section, "instant");
  }, [open]);

  const dragging = open && drag != null;
  // Not `translateY(0)` while open: any transform makes the sheet the containing block
  // of its `position: fixed` descendants (drag ghost, cancel zone, file drop zone).
  let transform = "translateY(100%)";
  if (dragging) transform = `translateY(${drag}px)`;
  else if (open) transform = "none";

  const endDrag = () => {
    gesture.current = null;
    setDrag(null);
  };

  const onPointerDown = (e: PointerEvent<HTMLElement>) => {
    const target = e.target as Element;
    // Only the sticky header drags, outside its controls and the tab row, which scrolls sideways.
    // React events also bubble up from portaled content (dialogs, the item menu),
    // which is not inside the sheet's DOM.
    if (
      !e.isPrimary ||
      !e.currentTarget.contains(target) ||
      !target.closest("[data-playlist-sticky]") ||
      target.closest("button, input, [role='menu'], [data-playlist-tabs]")
    ) {
      return;
    }
    e.currentTarget.setPointerCapture(e.pointerId);
    gesture.current = { x: e.clientX, y: e.clientY, time: e.timeStamp };
  };

  const onPointerMove = (e: PointerEvent<HTMLElement>) => {
    const start = gesture.current;
    if (!start) return;
    setDrag(Math.max(0, e.clientY - start.y));
  };

  const onPointerUp = (e: PointerEvent<HTMLElement>) => {
    const start = gesture.current;
    endDrag();
    if (!start) return;
    const swipe = verticalSwipe(e.clientX - start.x, e.clientY - start.y, e.timeStamp - start.time);
    if (swipe === "down") onClose();
  };

  return (
    <section
      ref={sectionRef}
      data-playlist-root
      role="dialog"
      aria-label="Playlist"
      inert={!open}
      className={cn(
        "fixed inset-0 z-[55] flex flex-col overflow-y-auto overscroll-contain bg-background pb-[max(1rem,env(safe-area-inset-bottom))] [overflow-anchor:none]",
        !dragging && "transition-transform duration-200 ease-out",
      )}
      style={{ transform, visibility: !open && slidOut ? "hidden" : undefined }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={endDrag}
    >
      {children}
    </section>
  );
}
