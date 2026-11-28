import { useEffect, useRef, type RefObject } from "react";
import type { RowHiddenBy } from "@/lib/player/playlist-filter";
import { parsePlaylistMarker } from "@/lib/player/playlist-markers";
import type { MediaItem } from "@/lib/player/types";
import { DragLayout } from "@/components/player/playlist/drag-layout";

type Rect = { left: number; top: number; right: number; bottom: number };

/**
 * True when the event carries files from the OS.
 * Array.from keeps this working if `types` is a DOMStringList without `.includes`.
 */
function hasFiles(e: DragEvent) {
  const types = e.dataTransfer?.types;
  if (!types) return false;
  return Array.from(types as ArrayLike<string>).includes("Files");
}

function contains(rect: Rect, x: number, y: number) {
  return rect.left <= x && x <= rect.right && rect.top <= y && y <= rect.bottom;
}

/** The visible part of `el`, clipped to the viewport. */
function visibleRect(el: HTMLElement): Rect {
  const r = el.getBoundingClientRect();
  return {
    left: Math.max(0, r.left),
    top: Math.max(0, r.top),
    right: Math.min(window.innerWidth, r.right),
    bottom: Math.min(window.innerHeight, r.bottom),
  };
}

/** Height of one media row plus the list's row gap, as the room a dropped file takes. */
function fileRowHeight(list: HTMLElement, items: MediaItem[]) {
  const rows = [...list.querySelectorAll<HTMLElement>("[data-playlist-index]")];
  const row =
    rows.find((el) => {
      const item = items[Number(el.dataset.playlistIndex)];
      return item && !parsePlaylistMarker(item.source) && el.offsetHeight > 0;
    }) ?? rows.find((el) => el.offsetHeight > 0);
  if (!row) return 0;
  const gap = parseFloat(window.getComputedStyle(list).rowGap) || 0;
  return row.getBoundingClientRect().height + gap;
}

/**
 * How long after the last drag* event a pointermove may treat the drag as
 * cancelled. Tablet/Windows drivers sometimes synthesize pointermove while a
 * file drag is still active; ignoring those keeps the blue outline stable.
 * A cancelled drag still clears once moves arrive after the quiet period.
 */
const POINTER_QUIET_MS = 400;

/**
 * Dropping files from the system onto the playlist section.
 * While files are dragged over the page, `zoneRef` outlines the section and
 * dims the rest of the page; over the section, the list opens a gap at the drop
 * position like a reorder drag does, or marks the section header to append to.
 * Native drag events do not reach the page when the drag leaves the window or
 * is cancelled, so everything is driven by window listeners and positioned via the DOM.
 */
export function usePlaylistFileDrop({
  items,
  hiddenBy,
  listRef,
  onDropFiles,
}: {
  items: MediaItem[];
  hiddenBy: readonly RowHiddenBy[];
  listRef: RefObject<HTMLUListElement | null>;
  /** Inserts the dropped files at playlist index `at`. */
  onDropFiles: (files: File[], at: number) => void;
}) {
  const zoneRef = useRef<HTMLDivElement>(null);
  const latest = useRef({ items, hiddenBy, onDropFiles });
  latest.current = { items, hiddenBy, onDropFiles };
  /** The open gap; null while the pointer is outside the section. */
  const layoutRef = useRef<DragLayout | null>(null);

  // A gap built for other rows would insert at a wrong position
  useEffect(() => {
    layoutRef.current?.clear();
    layoutRef.current = null;
  }, [items, hiddenBy]);

  useEffect(() => {
    /** Nesting depth of `dragenter` without `dragleave`; 0 once the drag left the page. */
    let depth = 0;
    /** Rows moved under the pointer since the drop slots were measured. */
    let scrolled = false;
    /** `performance.now()` of the last dragenter / dragover / dragleave / drop. */
    let lastDragEvent = 0;

    const noteDrag = () => {
      lastDragEvent = performance.now();
    };

    const section = () => zoneRef.current?.closest<HTMLElement>("[data-playlist-root]") ?? null;

    const closeGap = () => {
      layoutRef.current?.clear();
      layoutRef.current = null;
    };

    const end = () => {
      depth = 0;
      closeGap();
      if (zoneRef.current) zoneRef.current.style.display = "none";
    };

    /** Places the zone over the section and returns its bounds. */
    const placeZone = (): Rect | null => {
      const zone = zoneRef.current;
      const el = section();
      if (!zone || !el) return null;
      const rect = visibleRect(el);
      zone.style.display = "block";
      zone.style.left = `${rect.left}px`;
      zone.style.top = `${rect.top}px`;
      zone.style.width = `${Math.max(0, rect.right - rect.left)}px`;
      zone.style.height = `${Math.max(0, rect.bottom - rect.top)}px`;
      return rect;
    };

    const fileCount = (e: DragEvent) => {
      const files = [...(e.dataTransfer?.items ?? [])].filter((it) => it.kind === "file");
      return Math.max(1, files.length);
    };

    const updateGap = (e: DragEvent) => {
      const list = listRef.current;
      if (!list) return;
      const layout = layoutRef.current;
      if (!layout) {
        const { items, hiddenBy } = latest.current;
        const gapHeight = fileRowHeight(list, items) * fileCount(e);
        layoutRef.current = new DragLayout(
          list,
          items,
          { ids: new Set(), gapHeight },
          hiddenBy,
          e.clientY,
        );
        scrolled = false;
        return;
      }
      if (scrolled) {
        scrolled = false;
        layout.refresh(e.clientY);
        return;
      }
      layout.update(e.clientY);
    };

    const onDragEnter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      noteDrag();
      depth += 1;
      placeZone();
    };

    const onDragLeave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      noteDrag();
      depth = Math.max(0, depth - 1);
      if (depth === 0) end();
    };

    const onDragOver = (e: DragEvent) => {
      if (!hasFiles(e) || !e.dataTransfer) return;
      noteDrag();
      e.preventDefault();
      const rect = placeZone();
      if (!rect || !contains(rect, e.clientX, e.clientY)) {
        e.dataTransfer.dropEffect = "none";
        closeGap();
        return;
      }
      e.dataTransfer.dropEffect = "copy";
      updateGap(e);
    };

    const onDrop = (e: DragEvent) => {
      if (!hasFiles(e) || !e.dataTransfer) return;
      noteDrag();
      e.preventDefault();
      const rect = placeZone();
      const inside = !!rect && contains(rect, e.clientX, e.clientY);
      // Prefer the gap built during dragover. If the last dragover closed the gap
      // (pointer briefly outside the section), rebuild slots from the drop Y so
      // files do not silently fall to the end of the playlist.
      let at = layoutRef.current?.insert;
      if (at == null && inside && listRef.current) {
        const { items, hiddenBy } = latest.current;
        const gapHeight = fileRowHeight(listRef.current, items) * Math.max(1, e.dataTransfer.files.length);
        const layout = new DragLayout(
          listRef.current,
          items,
          { ids: new Set(), gapHeight },
          hiddenBy,
          e.clientY,
        );
        at = layout.insert;
        layout.clear();
      }
      if (at == null) at = latest.current.items.length;
      const files = [...e.dataTransfer.files];
      end();
      if (inside && files.length > 0) latest.current.onDropFiles(files, at);
    };

    const onScroll = () => {
      scrolled = true;
    };

    // Safety net for a cancelled drag that never delivered a final dragleave
    // (depth stuck > 0). Only act after the drag stream has been quiet so
    // mid-drag pointermoves from tablets / Windows do not hide the zone.
    const onPointerMove = () => {
      if (depth > 0 && performance.now() - lastDragEvent > POINTER_QUIET_MS) end();
    };

    window.addEventListener("dragenter", onDragEnter, true);
    window.addEventListener("dragleave", onDragLeave, true);
    window.addEventListener("dragover", onDragOver, true);
    window.addEventListener("drop", onDrop, true);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("pointermove", onPointerMove, true);
    return () => {
      window.removeEventListener("dragenter", onDragEnter, true);
      window.removeEventListener("dragleave", onDragLeave, true);
      window.removeEventListener("dragover", onDragOver, true);
      window.removeEventListener("drop", onDrop, true);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("pointermove", onPointerMove, true);
      end();
    };
  }, [listRef]);

  return { zoneRef };
}
