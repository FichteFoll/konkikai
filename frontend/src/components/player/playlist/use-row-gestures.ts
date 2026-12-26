import {
  useCallback,
  useRef,
  useState,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { copyToClipboard, vibrate } from "@/lib/player/feedback";
import {
  clampSwipeOffset,
  swipeActsOnSelection,
  type SwipeActionId,
} from "@/lib/player/swipe-actions";

export const SWIPE_THRESHOLD = 72;
/** Hold row body this long (without moving): copy title, or range-select when multi-selecting. */
const COPY_LONG_PRESS_MS = 480;

/** Viewport coordinates of a tap or click. */
export type ClientPoint = { x: number; y: number };

/** Taps on the row's buttons and menu belong to them, not to the row. */
function isFromRowChrome(target: EventTarget) {
  const el = target as HTMLElement;
  return Boolean(
    el.closest("button") ||
    el.closest("[role='menu']") ||
    el.closest("[role='menuitem']") ||
    el.closest("[data-radix-collection-item]"),
  );
}

function releaseCapture(event: ReactPointerEvent<HTMLElement>) {
  try {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  } catch {
    /* ignore */
  }
}

/**
 * Touch and mouse gestures on a playlist row body: swipe left / right,
 * double-tap to play, long-press to copy or range-select, Shift+click.
 * `swipeLeft` / `swipeRight` are the row's actions, already resolved by `swipeActionFor`;
 * a direction set to "none" does not slide.
 */
export function useRowGestures({
  id,
  copyLabel,
  playable,
  selecting,
  selected,
  swipeLeft,
  swipeRight,
  sharedSwipeOffset,
  sharedSwiping,
  onSharedSwipeOffset,
  onPlay,
  onToggleSelect,
  onShiftSelect,
  onSwipeLeft,
  onSwipeRight,
}: {
  id: string;
  copyLabel: string;
  /** Markers do not play on double-tap. */
  playable: boolean;
  selecting: boolean;
  selected: boolean;
  swipeLeft: SwipeActionId;
  swipeRight: SwipeActionId;
  sharedSwipeOffset?: number;
  sharedSwiping?: boolean;
  onSharedSwipeOffset?: (offset: number, swiping: boolean) => void;
  onPlay: (point: ClientPoint) => void;
  onToggleSelect: () => void;
  onShiftSelect: () => void;
  onSwipeLeft: () => void;
  onSwipeRight: () => void;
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
  /**
   * A swipe on a selected row drives every selected row
   * when its direction's action acts on the whole selection.
   */
  const bulkRow = selecting && selected && onSharedSwipeOffset != null;
  const actsOnSelection = (offset: number) =>
    offset < 0 ? swipeActsOnSelection(swipeLeft) : offset > 0 && swipeActsOnSelection(swipeRight);

  const resetSwipe = useCallback(() => {
    setOffsetX(0);
    setSwiping(false);
    startRef.current = null;
    axisRef.current = null;
    lastOffsetRef.current = 0;
    if (bulkRow) onSharedSwipeOffset?.(0, false);
  }, [bulkRow, onSharedSwipeOffset]);

  const clearCopyTimer = useCallback(() => {
    if (copyTimerRef.current != null) {
      window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = null;
    }
  }, []);

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    if (isFromRowChrome(event.target)) return;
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
        onShiftSelect();
        vibrate(12);
        return;
      }
      const text = copyLabel.trim();
      if (!text) return;
      void copyToClipboard(text);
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
      if (axisRef.current === "v" || (swipeLeft === "none" && swipeRight === "none")) {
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
    const next = clampSwipeOffset(dx, { left: swipeLeft, right: swipeRight });
    lastOffsetRef.current = next;
    // Local update = this row's sheet + reveals move immediately.
    // Shared offset only for a selection-wide action on a multi-selected group.
    setOffsetX(next);
    if (bulkRow) {
      if (actsOnSelection(next)) onSharedSwipeOffset!(next, true);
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
      releaseCapture(event);
      resetSwipe();
      return;
    }

    const fromChrome = isFromRowChrome(event.target);
    if (!fromChrome && axisRef.current === "h") {
      const finalOffset = lastOffsetRef.current;
      if (finalOffset <= -SWIPE_THRESHOLD && swipeLeft !== "none") {
        onSwipeLeft();
        vibrate(12);
      } else if (finalOffset >= SWIPE_THRESHOLD && swipeRight !== "none") {
        onSwipeRight();
        vibrate(12);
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
        onShiftSelect();
        lastTapRef.current = null;
      } else if (selecting) {
        onToggleSelect();
        lastTapRef.current = null;
      } else {
        // Single tap does not switch video — require double-tap / double-click.
        const now = Date.now();
        const prev = lastTapRef.current;
        if (prev && prev.id === id && now - prev.t < 380) {
          lastTapRef.current = null;
          if (playable) onPlay({ x: event.clientX, y: event.clientY });
        } else {
          lastTapRef.current = { id, t: now };
        }
      }
    }

    releaseCapture(event);
    resetSwipe();
  };

  const onPointerCancel = () => {
    clearCopyTimer();
    resetSwipe();
  };

  const onDoubleClick = (event: ReactMouseEvent<HTMLDivElement>) => {
    if (selecting) {
      onToggleSelect();
      return;
    }
    if (event.shiftKey) return;
    if (isFromRowChrome(event.target)) return;
    lastTapRef.current = null;
    if (playable) onPlay({ x: event.clientX, y: event.clientY });
  };

  // Active swiper: local offsetX. Other selected rows follow the shared offset
  // only in a direction whose action acts on the whole selection.
  const shared = sharedSwipeOffset ?? 0;
  const sharedFollow = selecting && selected && !swiping && actsOnSelection(shared) ? shared : 0;
  const offset = sharedFollow !== 0 ? sharedFollow : offsetX;
  const animating = !(swiping || !!(selecting && selected && sharedSwiping && sharedFollow !== 0));

  return {
    handlers: { onPointerDown, onPointerMove, onPointerUp, onPointerCancel, onDoubleClick },
    resetSwipe,
    /** Horizontal offset of the row sheet, px. */
    offset,
    /** Whether the sheet eases to its offset rather than following the finger. */
    animating,
  };
}
