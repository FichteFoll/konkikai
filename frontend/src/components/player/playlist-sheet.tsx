import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { centerCurrentRow } from "@/components/player/playlist/use-follow-current-row";
import { useDragToClose } from "@/lib/use-drag-to-close";
import { cn } from "@/lib/utils";

/** Matches the sheet's `duration-200` transition. */
const SLIDE_MS = 200;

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
  // Only the sticky header drags, outside its controls and the tab row, which scrolls sideways.
  const { drag, handlers } = useDragToClose("[data-playlist-sticky]", onClose);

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
      {...handlers}
    >
      {children}
    </section>
  );
}
