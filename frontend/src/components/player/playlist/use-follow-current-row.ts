import { useEffect, useRef, type RefObject } from "react";
import { findScroller, scrollerRect } from "@/components/player/playlist/drag-layout";

/** Breathing room between the revealed rows and the edges of the visible area. */
const MARGIN_PX = 8;

/**
 * The top of the viewport area in which rows are not covered by the sticky playlist header.
 * Uses the header's height rather than its position:
 * on a page that scrolls as a whole, the header only sticks once scrolled to.
 */
function visibleTop(list: HTMLElement, scroller: HTMLElement) {
  const header = list
    .closest("[data-playlist-root]")
    ?.querySelector<HTMLElement>("[data-playlist-sticky]");
  return scrollerRect(scroller).top + (header?.offsetHeight ?? 0) + MARGIN_PX;
}

/** Scrolls the current row to the top of the playlist when it first appears. */
export function useFollowCurrentRow(
  listRef: RefObject<HTMLElement | null>,
  currentId: string | null,
) {
  const revealed = useRef(false);

  useEffect(() => {
    const list = listRef.current;
    if (revealed.current || !list || currentId == null) return;
    const row = list.querySelector<HTMLElement>('li[aria-current="true"]');
    if (!row || row.getClientRects().length === 0) return;
    revealed.current = true;
    const scroller = findScroller(list);
    scroller.scrollBy({ top: row.getBoundingClientRect().top - visibleTop(list, scroller) });
  }, [listRef, currentId]);
}
