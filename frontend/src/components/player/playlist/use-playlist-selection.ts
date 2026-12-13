import { useCallback, useEffect, useRef, useState } from "react";
import { vibrate } from "@/lib/player/feedback";
import { rangeIds, visibleSelection, type RowHiddenBy } from "@/lib/player/playlist-filter";
import type { MediaItem } from "@/lib/player/types";

export type PlaylistSelectionChange = { selecting: boolean; selectedIds: string[] };

/**
 * Multi-select of playlist rows, with Shift+click ranges and the swipe
 * offset that all selected rows follow.
 */
export function usePlaylistSelection(
  items: MediaItem[],
  {
    onSelectionChange,
    selectionClearEpoch,
    hiddenBy,
  }: {
    onSelectionChange?: (state: PlaylistSelectionChange) => void;
    /** Increment to force-exit multi-select. */
    selectionClearEpoch: number;
    /** Per-row visibility; hidden rows are never selected. */
    hiddenBy: readonly RowHiddenBy[];
  },
) {
  const [selecting, setSelecting] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  /** Shared horizontal swipe offset for all selected rows while multi-selecting. */
  const [bulkSwipeOffset, setBulkSwipeOffset] = useState(0);
  const [bulkSwiping, setBulkSwiping] = useState(false);

  const onSharedSwipeOffset = useCallback((offset: number, swiping: boolean) => {
    setBulkSwipeOffset(offset);
    setBulkSwiping(swiping);
  }, []);
  /** Anchor for Shift+click range selection. */
  const selectAnchorRef = useRef<string | null>(null);
  /** Latest values for `shiftSelect`, which stays stable for the memoized rows. */
  const latestRef = useRef({ items, hiddenBy, selecting });
  latestRef.current = { items, hiddenBy, selecting };

  const exitSelect = useCallback(() => {
    setSelecting(false);
    setSelectedIds(new Set());
    selectAnchorRef.current = null;
  }, []);

  const enterSelect = useCallback((seedId: string) => {
    setSelecting(true);
    setSelectedIds(new Set([seedId]));
    selectAnchorRef.current = seedId;
    vibrate(14);
  }, []);

  const toggleSelect = useCallback((id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      if (next.size === 0) {
        // Deselecting the last item leaves multi-select entirely
        setSelecting(false);
        selectAnchorRef.current = null;
      } else {
        selectAnchorRef.current = id;
      }
      return next;
    });
  }, []);

  /** Shift+click: start multi-select, or select the inclusive range from the anchor. */
  const shiftSelect = useCallback(
    (id: string) => {
      const { items, hiddenBy, selecting } = latestRef.current;
      if (!selecting) {
        enterSelect(id);
        return;
      }
      const anchor = selectAnchorRef.current;
      const anchorKnown = anchor != null && items.some((i) => i.id === anchor);
      if (!anchorKnown || !items.some((i) => i.id === id)) {
        toggleSelect(id);
        return;
      }
      setSelectedIds(new Set(rangeIds(items, hiddenBy, anchor, id)));
      // Keep original anchor so further Shift+clicks extend from the same end.
    },
    [enterSelect, toggleSelect],
  );

  // Drop stale and hidden ids if the playlist or its view changes under us; exit if none left
  useEffect(() => {
    if (!selecting) return;
    setSelectedIds((prev) => {
      const next = visibleSelection(items, hiddenBy, prev);
      if (next.size === 0) {
        setSelecting(false);
        return next;
      }
      if (next.size === prev.size) {
        let same = true;
        for (const id of prev) {
          if (!next.has(id)) {
            same = false;
            break;
          }
        }
        if (same) return prev;
      }
      return next;
    });
  }, [items, hiddenBy, selecting]);

  // Click outside the playlist exits multi-select,
  // except in portaled dialogs and sheets (`[data-overlay]`) opened from it.
  // Important: only clear on a tap (pointerup with almost no movement).
  // pointerdown-based clearing was wiping selection on touch-scroll gestures
  // (finger starts on chrome / moves off the <ul> while scrolling).
  useEffect(() => {
    if (!selecting) return;
    let x = 0;
    let y = 0;
    const onDown = (e: PointerEvent) => {
      x = e.clientX;
      y = e.clientY;
    };
    const onUp = (e: PointerEvent) => {
      if (Math.abs(e.clientX - x) > 10 || Math.abs(e.clientY - y) > 10) return;
      const t = e.target;
      if (!(t instanceof Element)) return;
      if (t.closest("[data-playlist-root]")) return;
      if (t.closest("[data-playlist-selection-actions]")) return;
      if (t.closest("[data-overlay]")) return;
      exitSelect();
    };
    document.addEventListener("pointerdown", onDown, true);
    document.addEventListener("pointerup", onUp, true);
    return () => {
      document.removeEventListener("pointerdown", onDown, true);
      document.removeEventListener("pointerup", onUp, true);
    };
  }, [selecting, exitSelect]);

  // Tell parent so Add can become Delete / Next
  useEffect(() => {
    onSelectionChange?.({
      selecting,
      selectedIds: items.filter((i) => selectedIds.has(i.id)).map((i) => i.id),
    });
  }, [selecting, selectedIds, items, onSelectionChange]);

  useEffect(() => {
    if (selectionClearEpoch > 0) exitSelect();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional external clear signal
  }, [selectionClearEpoch]);

  const selectedIdsRef = useRef(selectedIds);
  selectedIdsRef.current = selectedIds;

  return {
    selecting,
    selectedIds,
    /** Current selection for pointer handlers that outlive a render. */
    selectedIdsRef,
    enterSelect,
    exitSelect,
    toggleSelect,
    shiftSelect,
    bulkSwipeOffset,
    bulkSwiping,
    onSharedSwipeOffset,
  };
}

export type PlaylistSelection = ReturnType<typeof usePlaylistSelection>;
