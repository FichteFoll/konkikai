import { useCallback, useRef, type PointerEvent as ReactPointerEvent, type RefObject } from "react";
import { vibrate } from "@/lib/player/feedback";
import {
  parsePlaylistMarker,
  sectionBlock,
  sectionDropTargets,
  withSectionBlocks,
} from "@/lib/player/playlist-markers";
import type { RowHiddenBy } from "@/lib/player/playlist-filter";
import type { MediaItem } from "@/lib/player/types";
import type { PlaylistSelection } from "@/components/player/playlist/use-playlist-selection";
import {
  DragLayout,
  findScroller,
  isDocumentScroller,
  moveDragGhost,
  scrollerRect,
  showCancelZone,
  showDragGhost,
  type DragBlock,
} from "@/components/player/playlist/drag-layout";

/** Hold grip this long (without moving) to enter multi-select. */
const GRIP_LONG_PRESS_MS = 450;
/** Movement beyond this cancels long-press and starts a normal drag. */
const GRIP_MOVE_PX = 8;

/** Auto-scroll zone at the scroller edges, px. */
const EDGE = 64;
/** Auto-scroll speed at the very edge, px per frame. */
const MAX_PX = 22;

/** The playlist tab under the pointer, or null. */
function tabAt(x: number, y: number): HTMLElement | null {
  return document.elementFromPoint(x, y)?.closest<HTMLElement>("[data-playlist-tab]") ?? null;
}

/** A playlist tab under a dragged row; `own` for the selected tab, which shows the row already. */
type DropTab = { list: string; own: boolean };

/** A section start marker drags its rows and closing marker along. */
function sectionDragBlock(items: MediaItem[], index: number): DragBlock | null {
  const marker = parsePlaylistMarker(items[index]?.source ?? "");
  if (marker?.kind !== "section") return null;
  const lines = items.map((it) => it.source);
  const block = sectionBlock(lines, index);
  const size = block.filter((i) => !parsePlaylistMarker(lines[i]!)).length;
  return {
    ids: new Set(block.map((i) => items[i]!.id)),
    canDropBefore: sectionDropTargets(lines),
    label: { title: marker.name, detail: String(size) },
    keepsSections: true,
  };
}

/** A single row; a separator drops only outside of sections, which it would split. */
function rowDragBlock(items: MediaItem[], index: number): DragBlock {
  const item = items[index]!;
  return {
    ids: new Set([item.id]),
    canDropBefore: parsePlaylistMarker(item.source)
      ? sectionDropTargets(items.map((it) => it.source))
      : undefined,
    label: { title: item.title, detail: item.episodeLabel ?? "" },
  };
}

/**
 * The selection, with the rows of its sections. With a section or a separator,
 * it drops only outside of sections.
 */
function selectionDragBlock(items: MediaItem[], selected: Set<string>): DragBlock {
  const lines = items.map((it) => it.source);
  const indices = new Set<number>();
  items.forEach((it, i) => {
    if (selected.has(it.id)) indices.add(i);
  });
  const markers = [...indices].map((i) => parsePlaylistMarker(lines[i]!)?.kind);
  if (!markers.includes("section")) {
    return {
      ids: selected,
      canDropBefore: markers.includes("separator") ? sectionDropTargets(lines) : undefined,
    };
  }
  return {
    ids: new Set([...withSectionBlocks(lines, indices)].map((i) => items[i]!.id)),
    canDropBefore: sectionDropTargets(lines),
    keepsSections: true,
  };
}

/**
 * Pointer-driven reorder (no dnd-kit).
 * Overlay position updates via DOM (no React per-frame); insert index only
 * changes when the slot changes — list length does not affect drag FPS.
 *
 * Multi-select: long-press the grip (without moving) to enter selection mode.
 * Escape or a drop onto the cancel zone ends a drag without moving anything.
 * With `onDropOnList`, a drop on another playlist tab hands the rows to that list.
 */
export function usePlaylistDrag({
  items,
  hiddenBy,
  listRef,
  selection,
  onReorderMany,
  onMoveWithSections,
  onDropOnList,
}: {
  items: MediaItem[];
  /** Visibility of each row, from the playlist view; drop slots follow it. */
  hiddenBy: readonly RowHiddenBy[];
  listRef: RefObject<HTMLUListElement | null>;
  selection: PlaylistSelection;
  onReorderMany: (ids: string[], to: number) => void;
  /** Moves rows that include whole sections, `to` counted as for `onReorderMany`. */
  onMoveWithSections: (ids: string[], to: number) => void;
  /** Rows dropped on the playlist tab of list `list` (`data-playlist-tab`). */
  onDropOnList?: (ids: string[], list: string) => void;
}) {
  const { selecting, selectedIdsRef, enterSelect, toggleSelect, shiftSelect } = selection;
  /**
   * Latest props for the grip handler, which stays stable for the memoized rows.
   * A gesture uses the values of its pointer-down throughout.
   */
  const latestRef = useRef({
    items,
    hiddenBy,
    selecting,
    onReorderMany,
    onMoveWithSections,
    onDropOnList,
  });
  latestRef.current = {
    items,
    hiddenBy,
    selecting,
    onReorderMany,
    onMoveWithSections,
    onDropOnList,
  };
  const overlayRef = useRef<HTMLDivElement>(null);
  const cancelZoneRef = useRef<HTMLDivElement>(null);
  /** Bounds of the cancel zone while a drag is in progress. */
  const cancelZoneRectRef = useRef<DOMRect | null>(null);
  /** Set while a drag is in progress. */
  const layoutRef = useRef<DragLayout | null>(null);
  const longPressTimerRef = useRef<number | null>(null);
  const longPressFiredRef = useRef(false);

  const clearLongPress = useCallback(() => {
    if (longPressTimerRef.current != null) {
      window.clearTimeout(longPressTimerRef.current);
      longPressTimerRef.current = null;
    }
  }, []);

  /** Continuous edge auto-scroll while dragging (common list UX). */
  const autoScrollRafRef = useRef<number | null>(null);
  const lastPointerYRef = useRef(0);

  const stopAutoScroll = useCallback(() => {
    if (autoScrollRafRef.current != null) {
      cancelAnimationFrame(autoScrollRafRef.current);
      autoScrollRafRef.current = null;
    }
  }, []);

  const autoScrollTick = useCallback(() => {
    autoScrollRafRef.current = null;
    const layout = layoutRef.current;
    if (!layout) return;

    const el = findScroller(listRef.current);
    const y = lastPointerYRef.current;
    const rect = scrollerRect(el);

    let dy = 0;
    if (y < rect.top + EDGE) {
      const t = Math.min(1, Math.max(0, (rect.top + EDGE - y) / EDGE));
      dy = -Math.ceil(MAX_PX * t * t);
    } else if (y > rect.bottom - EDGE) {
      const t = Math.min(1, Math.max(0, (y - (rect.bottom - EDGE)) / EDGE));
      dy = Math.ceil(MAX_PX * t * t);
    }

    if (dy !== 0) {
      const prev = el.scrollTop;
      el.scrollTop = prev + dy;
      if (el.scrollTop === prev && isDocumentScroller(el)) {
        window.scrollBy(0, dy);
      }
      // Layout shifted — refresh hit targets and gap under the pointer
      layout.refresh(y);
    }

    autoScrollRafRef.current = requestAnimationFrame(autoScrollTick);
  }, [listRef]);

  const ensureAutoScroll = useCallback(
    (clientY: number) => {
      lastPointerYRef.current = clientY;
      if (autoScrollRafRef.current == null) {
        autoScrollRafRef.current = requestAnimationFrame(autoScrollTick);
      }
    },
    [autoScrollTick],
  );

  /** Pointer over the cancel zone; highlights it. */
  const hoverCancelZone = useCallback((x: number, y: number) => {
    const rect = cancelZoneRectRef.current;
    const zone = cancelZoneRef.current;
    const over = !!rect && rect.left <= x && x <= rect.right && rect.top <= y && y <= rect.bottom;
    if (zone) zone.toggleAttribute("data-over", over);
    return over;
  }, []);

  /** The tab highlighted as the drop target while a drag is over it. */
  const dropTabRef = useRef<HTMLElement | null>(null);

  /** Pointer over a playlist tab; highlights it unless it is the selected one. */
  const hoverDropTab = useCallback((x: number, y: number): DropTab | null => {
    const tab = latestRef.current.onDropOnList ? tabAt(x, y) : null;
    const own = tab?.getAttribute("aria-selected") === "true";
    const target = own ? null : tab;
    if (target !== dropTabRef.current) {
      dropTabRef.current?.removeAttribute("data-drop-over");
      target?.setAttribute("data-drop-over", "");
      dropTabRef.current = target;
    }
    return tab ? { list: tab.dataset.playlistTab ?? "", own } : null;
  }, []);

  /**
   * Ends the drag, moving the dragged rows to the drop position on `commit`,
   * or into list `dropList` when they were dropped on its tab.
   */
  const endDrag = useCallback(
    (commit: boolean, dropList: string | null = null) => {
      const layout = layoutRef.current;
      if (!layout) return;
      layoutRef.current = null;
      stopAutoScroll();
      layout.clear();
      if (overlayRef.current) overlayRef.current.style.display = "none";
      if (cancelZoneRef.current) cancelZoneRef.current.style.display = "none";
      cancelZoneRectRef.current = null;
      dropTabRef.current?.removeAttribute("data-drop-over");
      dropTabRef.current = null;

      document.documentElement.style.overscrollBehavior = "";
      document.body.style.overscrollBehavior = "";
      document.body.style.touchAction = "";

      const ids = layout.draggedIds();
      if (!commit || ids.length === 0) return;
      if (dropList != null) {
        latestRef.current.onDropOnList?.(ids, dropList);
        return;
      }
      // `insert` is an index among the rows that were not dragged
      if (layout.block.keepsSections) latestRef.current.onMoveWithSections(ids, layout.insert);
      else latestRef.current.onReorderMany(ids, layout.insert);
    },
    [stopAutoScroll],
  );

  const beginDrag = useCallback(
    (
      event: PointerEvent,
      block: DragBlock,
      items: MediaItem[],
      hiddenBy: readonly RowHiddenBy[],
    ) => {
      const root = listRef.current;
      if (!root) return false;
      const layout = new DragLayout(root, items, block, hiddenBy, event.clientY);
      layoutRef.current = layout;

      // Prevent pull-to-refresh / swipe navigation, but do NOT lock body
      // overflow — on a narrow host the document is the playlist scroller, and
      // overflow:hidden would make edge auto-scroll impossible.
      document.documentElement.style.overscrollBehavior = "none";
      document.body.style.overscrollBehavior = "none";
      document.body.style.touchAction = "none";

      if (overlayRef.current)
        showDragGhost(overlayRef.current, layout, event.clientX, event.clientY);
      if (cancelZoneRef.current)
        cancelZoneRectRef.current = showCancelZone(cancelZoneRef.current, findScroller(root));

      vibrate(8);
      // Kick the auto-scroll loop immediately (pointer may already be at an edge)
      ensureAutoScroll(event.clientY);
      return true;
    },
    [listRef, ensureAutoScroll],
  );

  const onGripPointerDown = useCallback(
    (index: number, event: ReactPointerEvent<HTMLButtonElement>) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();

      const pointerId = event.pointerId;
      const target = event.currentTarget;
      const startX = event.clientX;
      const startY = event.clientY;
      let dragging = false;
      let moved = false;
      let finished = false;
      let cancelled = false;
      let dropList: string | null = null;
      longPressFiredRef.current = false;
      const { items, hiddenBy, selecting: inSelectMode } = latestRef.current;
      const item = items[index];
      const rangeSelect = event.shiftKey;
      const grippedSelected = !!(item && selectedIdsRef.current.has(item.id));

      clearLongPress();
      if (!inSelectMode) {
        longPressTimerRef.current = window.setTimeout(() => {
          longPressTimerRef.current = null;
          longPressFiredRef.current = true;
          if (item) enterSelect(item.id);
        }, GRIP_LONG_PRESS_MS);
      }

      // Prefer capture, but never rely on the grip remaining in the DOM —
      // multi-drag sets display:none on selected rows, which makes Firefox
      // drop capture without always delivering pointerup to the target.
      try {
        target.setPointerCapture(pointerId);
      } catch {
        /* ignore */
      }

      const cleanup = () => {
        document.removeEventListener("pointermove", onMove);
        document.removeEventListener("pointerup", onUp);
        document.removeEventListener("pointercancel", onCancel);
        window.removeEventListener("keydown", onKeyDown, true);
        target.removeEventListener("lostpointercapture", onLostCapture);
        try {
          if (target.hasPointerCapture?.(pointerId)) {
            target.releasePointerCapture(pointerId);
          }
        } catch {
          /* ignore */
        }
      };

      const finish = () => {
        if (finished) return;
        finished = true;
        clearLongPress();
        cleanup();
        if (dragging) {
          endDrag(!cancelled, dropList);
          return;
        }
        // Multi-select only: zero-movement grip click toggles that row,
        // or selects the range from the anchor with Shift.
        if (inSelectMode && !moved && !longPressFiredRef.current && item) {
          if (rangeSelect) shiftSelect(item.id);
          else toggleSelect(item.id);
        }
      };

      const onMove = (e: PointerEvent) => {
        if (e.pointerId !== pointerId) return;
        if (longPressFiredRef.current && !dragging) return;
        const dx = e.clientX - startX;
        const dy = e.clientY - startY;
        if (Math.abs(dx) > GRIP_MOVE_PX || Math.abs(dy) > GRIP_MOVE_PX) {
          moved = true;
        }
        if (!dragging && moved) {
          clearLongPress();
          // In select mode, only selected grips start a multi-drag; unselected
          // grips stay clickable for toggle (handled on pointerup).
          if (inSelectMode && !grippedSelected) return;
          const block = inSelectMode
            ? selectionDragBlock(items, selectedIdsRef.current)
            : (sectionDragBlock(items, index) ?? rowDragBlock(items, index));
          dragging = beginDrag(e, block, items, hiddenBy);
        }
        if (!dragging) return;

        if (overlayRef.current) moveDragGhost(overlayRef.current, e.clientX, e.clientY);
        // The zone may sit in the auto-scroll edge, which must not scroll while over it
        if (hoverCancelZone(e.clientX, e.clientY)) {
          stopAutoScroll();
          return;
        }
        if (hoverDropTab(e.clientX, e.clientY)) {
          stopAutoScroll();
          layoutRef.current?.hideGap();
          return;
        }
        // Edge auto-scroll of the playlist column (viewport-relative scroller edges)
        ensureAutoScroll(e.clientY);
        layoutRef.current?.update(e.clientY);
      };

      const onUp = (e: PointerEvent) => {
        if (e.pointerId !== pointerId) return;
        const tab = dragging ? hoverDropTab(e.clientX, e.clientY) : null;
        // A drop on the shown list's own tab changes nothing, like one on the cancel zone.
        if (hoverCancelZone(e.clientX, e.clientY) || tab?.own) cancelled = true;
        else dropList = tab?.list ?? null;
        finish();
      };

      // The grip does not let the browser pan, so this is the system taking over
      // (call, rotation, gesture navigation), never an intended drop.
      const onCancel = (e: PointerEvent) => {
        if (e.pointerId !== pointerId) return;
        cancelled = true;
        finish();
      };

      const onKeyDown = (e: KeyboardEvent) => {
        if (e.key !== "Escape" || !dragging) return;
        // Captured first on window, so that dialogs, sheets and selection mode do not react too
        e.preventDefault();
        e.stopPropagation();
        cancelled = true;
        finish();
      };

      const onLostCapture = (e: PointerEvent) => {
        if (e.pointerId !== pointerId) return;
        // Firefox: display:none on the capturing grip drops capture mid-drag.
        // Document listeners still receive move/up; only finish if the pointer
        // is already up (buttons === 0). Otherwise keep going via document.
        if (e.buttons === 0) finish();
      };

      document.addEventListener("pointermove", onMove);
      document.addEventListener("pointerup", onUp);
      document.addEventListener("pointercancel", onCancel);
      window.addEventListener("keydown", onKeyDown, true);
      target.addEventListener("lostpointercapture", onLostCapture);
    },
    [
      selectedIdsRef,
      enterSelect,
      clearLongPress,
      beginDrag,
      endDrag,
      toggleSelect,
      shiftSelect,
      ensureAutoScroll,
      stopAutoScroll,
      hoverCancelZone,
      hoverDropTab,
    ],
  );

  return { overlayRef, cancelZoneRef, onGripPointerDown };
}
