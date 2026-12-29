import { useRef, useState, type MouseEvent, type PointerEvent } from "react";
import { SWIPE_MIN_PX, verticalSwipe } from "@/lib/player/vertical-swipe";

type Gesture = { id: number; x: number; y: number; time: number };

/** Parts of a drag zone that keep their own gestures. The handle is a button, but drags. */
const CONTROLS = "button:not([data-sheet-handle]), input, [role='menu'], [data-playlist-tabs]";

/**
 * Lets a sheet be dragged down by the elements inside it that match `zone`,
 * which need `touch-action: none`.
 * `drag` is the distance in px to move the sheet by, null while it is not dragged.
 */
export function useDragToClose(zone: string, onClose: () => void) {
  const [drag, setDrag] = useState<number | null>(null);
  const gesture = useRef<Gesture | null>(null);
  /** Whether the last gesture moved, so that the click it ends with is not a tap on the handle. */
  const moved = useRef(false);

  const end = () => {
    gesture.current = null;
    setDrag(null);
  };

  const onPointerDown = (e: PointerEvent<HTMLElement>) => {
    const target = e.target as Element;
    // React events also bubble up from portaled content (dialogs, the item menu),
    // which is not inside the sheet's DOM.
    if (
      !e.isPrimary ||
      e.button !== 0 ||
      !e.currentTarget.contains(target) ||
      !target.closest(zone) ||
      target.closest(CONTROLS)
    ) {
      return;
    }
    // On the target and not on the sheet, since the click goes to the capturing element.
    target.setPointerCapture(e.pointerId);
    moved.current = false;
    gesture.current = { id: e.pointerId, x: e.clientX, y: e.clientY, time: e.timeStamp };
  };

  const onPointerMove = (e: PointerEvent<HTMLElement>) => {
    const start = gesture.current;
    if (start?.id !== e.pointerId) return;
    if (Math.hypot(e.clientX - start.x, e.clientY - start.y) >= SWIPE_MIN_PX) moved.current = true;
    setDrag(Math.max(0, e.clientY - start.y));
  };

  const onPointerUp = (e: PointerEvent<HTMLElement>) => {
    const start = gesture.current;
    if (start?.id !== e.pointerId) return;
    end();
    const swipe = verticalSwipe(e.clientX - start.x, e.clientY - start.y, e.timeStamp - start.time);
    if (swipe === "down") onClose();
  };

  const onPointerCancel = (e: PointerEvent<HTMLElement>) => {
    if (gesture.current?.id === e.pointerId) end();
  };

  const onClickCapture = (e: MouseEvent<HTMLElement>) => {
    // Clicks by keyboard have no detail.
    const onHandle = (e.target as Element).closest("[data-sheet-handle]");
    if (onHandle && moved.current && e.detail > 0) e.stopPropagation();
  };

  return {
    drag,
    handlers: { onPointerDown, onPointerMove, onPointerUp, onPointerCancel, onClickCapture },
  };
}
