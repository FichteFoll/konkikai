import { useEffect, useRef, type RefObject } from "react";
import { findScroller, scrollerRect } from "@/components/player/playlist/drag-layout";

/** Rows after the current one that stay on-screen when playback moves on. */
const FOLLOWING_ROWS = 2;
/** Breathing room between the revealed rows and the edges of the visible area. */
const MARGIN_PX = 8;

/**
 * The vertical part of the viewport in which rows are not covered,
 * neither by the sticky playlist header nor by the fixed transport bar.
 * Uses the header's height rather than its position:
 * on a page that scrolls as a whole, the header only sticks once scrolled to.
 */
function visibleArea(list: HTMLElement, scroller: HTMLElement) {
  const rect = scrollerRect(scroller);
  const header = list
    .closest("[data-playlist-root]")
    ?.querySelector<HTMLElement>("[data-playlist-sticky]");
  const bar = document.querySelector("[data-transport-bar]");
  return {
    top: rect.top + (header?.offsetHeight ?? 0) + MARGIN_PX,
    bottom: Math.min(rect.bottom, bar?.getBoundingClientRect().top ?? Infinity) - MARGIN_PX,
  };
}

/** Item rows that are not hidden by a filter or a collapsed section, in order. */
function shownItemRows(list: HTMLElement) {
  return Array.from(
    list.querySelectorAll<HTMLElement>("li[data-playlist-index]:not([data-section-end])"),
  ).filter((row) => row.getClientRects().length > 0);
}

/** The shown rows and the position of the current one among them, if it is shown. */
function locateCurrentRow(list: HTMLElement) {
  const rows = shownItemRows(list);
  const index = rows.findIndex((row) => row.getAttribute("aria-current") === "true");
  return index < 0 ? null : { rows, index };
}

/** Scrolls the current row to the middle of the visible area; false if it is not shown. */
function centerCurrentRow(list: HTMLElement) {
  const located = locateCurrentRow(list);
  if (!located) return false;
  const current = located.rows[located.index].getBoundingClientRect();
  const scroller = findScroller(list);
  const area = visibleArea(list, scroller);
  const delta = (current.top + current.bottom) / 2 - (area.top + area.bottom) / 2;
  if (Math.abs(delta) >= 1) scroller.scrollBy({ top: delta, behavior: "instant" });
  return true;
}

/** Input that shows the user scrolling on their own. */
const USER_SCROLL_EVENTS = ["wheel", "touchstart", "pointerdown", "keydown"] as const;

/**
 * Centers the current row again whenever the layout shifts it, until the user takes over.
 * Right after loading, content above the playlist still changes size:
 * the host UI drops the now-playing block once `/api/capabilities` answers,
 * and room users and covers arrive later.
 * Returns a function that stops it.
 */
function keepCurrentRowCentered(list: HTMLElement) {
  const observer = new ResizeObserver(() => centerCurrentRow(list));
  observer.observe(document.body);
  observer.observe(list);
  const stop = () => {
    observer.disconnect();
    for (const type of USER_SCROLL_EVENTS) window.removeEventListener(type, stop, true);
  };
  for (const type of USER_SCROLL_EVENTS) {
    window.addEventListener(type, stop, { capture: true, passive: true });
  }
  return stop;
}

/** Scrolls just far enough to show the current row and the rows following it, if it is on-screen. */
function followCurrentRow(list: HTMLElement) {
  const located = locateCurrentRow(list);
  if (!located) return;
  const { rows, index } = located;
  const current = rows[index].getBoundingClientRect();
  const scroller = findScroller(list);
  const area = visibleArea(list, scroller);
  if (current.bottom <= area.top || current.top >= area.bottom) return;
  const last = rows[Math.min(index + FOLLOWING_ROWS, rows.length - 1)].getBoundingClientRect();
  // Never so far that the current row itself would scroll out at the top.
  const delta = Math.min(Math.max(last.bottom - area.bottom, 0), current.top - area.top);
  if (Math.abs(delta) < 1) return;
  scroller.scrollBy({ top: delta, behavior: "smooth" });
}

/**
 * Centers the current row when it first appears, and keeps it centered while the page settles.
 * When the current row changes while it is on-screen,
 * scrolls just far enough to keep it and the rows following it on-screen too.
 */
export function useFollowCurrentRow(
  listRef: RefObject<HTMLElement | null>,
  currentId: string | null,
) {
  const revealed = useRef(false);

  useEffect(() => {
    const list = listRef.current;
    if (!list || currentId == null) return;
    if (revealed.current) {
      followCurrentRow(list);
      return;
    }
    if (!centerCurrentRow(list)) return;
    revealed.current = true;
    // Stops when the current row changes, too: following takes over from there.
    return keepCurrentRowCentered(list);
  }, [listRef, currentId]);
}
