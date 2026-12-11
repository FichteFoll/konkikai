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

/**
 * Scrolls the current row to the top of the playlist when it first appears.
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
    const rows = shownItemRows(list);
    const index = rows.findIndex((row) => row.getAttribute("aria-current") === "true");
    if (index < 0) return;
    const current = rows[index].getBoundingClientRect();
    const scroller = findScroller(list);
    const area = visibleArea(list, scroller);

    if (!revealed.current) {
      revealed.current = true;
      scroller.scrollBy({ top: current.top - area.top });
      return;
    }

    if (current.bottom <= area.top || current.top >= area.bottom) return;
    const last = rows[Math.min(index + FOLLOWING_ROWS, rows.length - 1)].getBoundingClientRect();
    // Never so far that the current row itself would scroll out at the top.
    const delta = Math.min(Math.max(last.bottom - area.bottom, 0), current.top - area.top);
    if (Math.abs(delta) < 1) return;
    scroller.scrollBy({ top: delta, behavior: "smooth" });
  }, [listRef, currentId]);
}
