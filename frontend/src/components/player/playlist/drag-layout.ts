import type { RowHiddenBy } from "@/lib/player/playlist-filter";
import { resolveDropRank, sectionAppendRank, type DropRow } from "@/lib/player/playlist-drop";
import { parsePlaylistMarker } from "@/lib/player/playlist-markers";
import type { MediaItem } from "@/lib/player/types";

/** Rows dragged together: the multi-selection, or a section with its rows. */
export type DragBlock = {
  ids: Set<string>;
  /** Restricts the drop slots to those in front of these rows. */
  canDropBefore?: (index: number) => boolean;
  /** Ghost text instead of the list of dragged rows. */
  label?: { title: string; detail: string };
  /** The block contains whole sections, which keep their rows on drop. */
  keepsSections?: boolean;
  /** Gap height for a block of rows that are not in the list yet, such as dropped files. */
  gapHeight?: number;
};

type DropSlot = { rank: number; y: number };

/** The middle band of a section header row, which appends to the section. */
type HeaderBand = { el: HTMLElement; rank: number; top: number; bottom: number };

function playlistRows(root: HTMLElement) {
  return root.querySelectorAll<HTMLElement>("[data-playlist-index]");
}

function rowIndex(el: HTMLElement) {
  return Number(el.dataset.playlistIndex);
}

/**
 * The list's DOM during a drag: the dragged rows are taken out of flow and
 * a gap of their height opens at the drop slot nearest to the pointer,
 * or the section header under the pointer is marked as the drop target.
 * Styles are set directly, so a drag does not re-render the list.
 */
export class DragLayout {
  /** Drop position as an index among the rows that are not dragged. */
  insert: number;
  /** The section header row marked as the drop target, if any. */
  private header: HTMLElement | null = null;
  private slots: DropSlot[] = [];
  private headerBands: HeaderBand[] = [];
  /** The list root's client rect the slots were measured against. */
  private measuredRoot = { top: 0, height: 0 };
  private readonly blockHeight: number;
  /** Rest rank per playlist index; -1 for dragged rows. */
  private readonly restRanks: number[];
  /** Rest rank the first dragged row had; nothing moves when dropped there. */
  private readonly origin: number;
  /** Drop rank of the slot at the top edge of each visible rest row, by playlist index. */
  private readonly slotRanks = new Map<number, number>();
  /** Drop rank of the slot at the list bottom. */
  private readonly endRank: number | null;
  /** Playlist indices of the visible rest rows; the bottom of the last one is the end slot. */
  private readonly visibleRows = new Set<number>();
  /** Append rank of each visible section header the block may drop onto. */
  private readonly headerRanks = new Map<number, number>();
  /** The row edge marked as where a consecutive block came from, if it can drop back there. */
  private readonly originMark: { index: number; edge: "top" | "bottom" } | null;
  /** The row carrying the origin mark. */
  private originRow: HTMLElement | null = null;
  /** Where the origin mark's edge sits in the list root, measured with the slots. */
  private originOffset: { top: number; left: number } | null = null;
  /** Dashed box over the gap while the block would drop back where it came from. */
  private originBox: HTMLElement | null = null;

  constructor(
    private readonly root: HTMLElement,
    readonly items: MediaItem[],
    readonly block: DragBlock,
    hiddenBy: readonly RowHiddenBy[],
    clientY: number,
  ) {
    // Everything but the row positions is fixed for the drag, so it is
    // computed once here instead of on every re-measure during auto-scroll.
    this.restRanks = [];
    const rows: DropRow[] = [];
    const dragged = new Set<number>();
    let origin: number | null = null;
    items.forEach((_, i) => {
      if (this.isDragged(i)) {
        this.restRanks.push(-1);
        dragged.add(i);
        origin ??= rows.length;
        return;
      }
      this.restRanks.push(rows.length);
      rows.push({
        visible: hiddenBy[i] === null,
        collapsed: hiddenBy[i] === "collapse",
        canDropBefore: block.canDropBefore?.(i) ?? true,
      });
    });
    this.origin = origin ?? rows.length;

    const lines = items.map((it) => it.source);
    this.restRanks.forEach((rank, i) => {
      if (rank < 0 || !rows[rank]!.visible) return;
      this.visibleRows.add(i);
      const slot = resolveDropRank(rows, rank, this.origin);
      if (slot != null) this.slotRanks.set(i, slot);
      // Header targets only for blocks without markers, which may enter sections.
      if (!block.canDropBefore && parsePlaylistMarker(lines[i]!)?.kind === "section") {
        this.headerRanks.set(i, sectionAppendRank(lines, i, dragged));
      }
    });
    this.endRank =
      this.visibleRows.size === 0 ? null : resolveDropRank(rows, rows.length, this.origin);
    this.originMark = this.findOriginMark(dragged);

    // Measure real block size while rows are still fully laid out
    this.blockHeight = this.measureBlockHeight();
    // Hide selected (display:none → no flex gap ghosts), pack unselected, open gap
    this.applyRowShifts(0);
    this.cacheDropSlots();
    const band = this.headerBandAt(clientY);
    this.insert = band?.rank ?? this.nearestSlot(clientY);
    this.markHeader(band?.el ?? null);
    this.applyRowShifts(band ? Infinity : this.insert);
    this.markOrigin();
    this.showOrigin();
  }

  /** Dragged ids in playlist order. */
  draggedIds() {
    return this.items.filter((i) => this.block.ids.has(i.id)).map((i) => i.id);
  }

  /**
   * Marks the section header under the pointer, without a gap,
   * or moves the gap to the slot nearest to the pointer.
   */
  update(clientY: number) {
    const band = this.headerBandAt(clientY);
    const next = band?.rank ?? this.nearestSlot(clientY);
    const header = band?.el ?? null;
    // A header's append rank can equal a slot's rank, so compare both.
    if (next === this.insert && header === this.header) return;
    this.insert = next;
    this.markHeader(header);
    this.applyRowShifts(header ? Infinity : next);
    this.showOrigin();
  }

  /**
   * Closes the gap while the pointer is away from the list, over a playlist tab;
   * the next `update` opens it again.
   */
  hideGap() {
    if (this.insert === -1) return;
    this.insert = -1;
    this.markHeader(null);
    this.applyRowShifts(Infinity);
  }

  /**
   * Follows the slots after the list scrolled under the pointer.
   * Scrolling moves all rows with the list root, so the slots shift by the
   * root's offset; only a changed list height (rows appeared or disappeared)
   * needs a re-measure of every row.
   */
  refresh(clientY: number) {
    const { top, height } = this.root.getBoundingClientRect();
    if (height === this.measuredRoot.height) {
      this.shiftDropSlots(top - this.measuredRoot.top);
      this.measuredRoot.top = top;
    } else {
      this.cacheDropSlots();
    }
    this.update(clientY);
  }

  clear() {
    playlistRows(this.root).forEach((el) => {
      el.style.transform = "";
      el.style.opacity = "";
      el.style.transition = "";
      el.style.height = "";
      el.style.overflow = "";
      el.style.margin = "";
      el.style.padding = "";
      el.style.borderWidth = "";
      el.style.minHeight = "";
      el.style.display = "";
      el.style.outline = "";
      el.style.outlineOffset = "";
      delete el.dataset.dragOrigin;
    });
    this.originBox?.remove();
    this.originBox = null;
    this.header = null;
  }

  private isDragged(index: number) {
    return this.block.ids.has(this.items[index]?.id ?? "");
  }

  /**
   * The edge of the visible row at the slot that puts the block back where it was:
   * the top of the row the slot is in front of, or the bottom of the last row.
   * Only for a consecutive block, as a scattered one has no single place to return to.
   */
  private findOriginMark(dragged: ReadonlySet<number>) {
    const indices = [...dragged];
    if (indices.length === 0) return null;
    if (Math.max(...indices) - Math.min(...indices) + 1 !== indices.length) return null;
    for (const [index, rank] of this.slotRanks) {
      if (rank === this.origin) return { index, edge: "top" as const };
    }
    if (this.endRank !== this.origin) return null;
    const last = Math.max(...this.visibleRows);
    return { index: last, edge: "bottom" as const };
  }

  /** Styled by `[data-drag-origin]` in the global stylesheet. */
  private markOrigin() {
    const mark = this.originMark;
    if (!mark) return;
    playlistRows(this.root).forEach((el) => {
      if (rowIndex(el) === mark.index) this.originRow = el;
    });
  }

  /**
   * The origin as a dashed line at its edge, or, while the gap is open there,
   * as a dashed box filling the gap, so that the empty space reads as the block's old place.
   * The box is a list item of its own, since the rows clip their content.
   */
  private showOrigin() {
    const mark = this.originMark;
    const row = this.originRow;
    if (!mark || !row) return;
    const offset = this.originOffset;
    const filled = offset != null && this.header == null && this.insert === this.origin;
    if (filled) delete row.dataset.dragOrigin;
    else row.dataset.dragOrigin = mark.edge;
    if (!filled) {
      if (this.originBox) this.originBox.style.display = "none";
      return;
    }
    if (!this.originBox) {
      // Styled by `[data-drag-origin-box]` in the global stylesheet.
      this.originBox = document.createElement("li");
      this.originBox.setAttribute("aria-hidden", "true");
      this.originBox.dataset.dragOriginBox = "";
      this.root.appendChild(this.originBox);
    }
    const box = this.originBox.style;
    box.display = "";
    box.top = `${offset.top}px`;
    box.left = `${offset.left}px`;
    box.height = `${this.blockHeight}px`;
  }

  private markHeader(el: HTMLElement | null) {
    if (el === this.header) return;
    if (this.header) {
      this.header.style.outline = "";
      this.header.style.outlineOffset = "";
    }
    if (el) {
      el.style.outline = "2px solid var(--playing)";
      // Inside the row, so that the scroller does not clip it at the list edges
      el.style.outlineOffset = "-2px";
    }
    this.header = el;
  }

  /**
   * Pixel height freed in the list when the selection is taken out of flow.
   * Measured as a real before/after layout delta so flex gap, borders, and
   * subpixels are exact (summing heights + (n-1)×gap under-counts by ~1 gap).
   */
  private measureBlockHeight() {
    if (this.block.ids.size === 0) return this.block.gapHeight ?? 0;
    const targets: HTMLElement[] = [];
    playlistRows(this.root).forEach((el) => {
      if (this.isDragged(rowIndex(el))) targets.push(el);
    });
    if (targets.length === 0) return 0;
    const before = this.root.getBoundingClientRect().height;
    for (const el of targets) el.style.display = "none";
    const after = this.root.getBoundingClientRect().height;
    for (const el of targets) el.style.display = "";
    return Math.max(0, before - after);
  }

  /**
   * Drop slots: the top edge of each visible row with an allowed position
   * in the gap above it, and the bottom of the list. The slot nearest to the
   * pointer wins, so that a block that must not enter a section switches
   * from in front of it to behind it at its middle.
   * Section headers additionally get their middle band as a target.
   * Measured with transforms cleared so the open gap does not skew targets.
   */
  private cacheDropSlots() {
    const rows = [...playlistRows(this.root)].filter((el) => this.visibleRows.has(rowIndex(el)));
    // Clear, read and restore in separate passes, so that the reads cost one
    // layout in total instead of one per row.
    const transforms = rows.map((el) => el.style.transform);
    for (const el of rows) el.style.transform = "";
    const rootRect = this.root.getBoundingClientRect();
    const rects = rows.map((el) => el.getBoundingClientRect());
    rows.forEach((el, n) => {
      el.style.transform = transforms[n]!;
    });
    this.measuredRoot = { top: rootRect.top, height: rootRect.height };

    const slots: DropSlot[] = [];
    const bands: HeaderBand[] = [];
    let bottom: number | null = null;
    rows.forEach((el, n) => {
      const i = rowIndex(el);
      const r = rects[n]!;
      const sectionEnd = el.dataset.sectionEnd != null;
      // `hiddenBy` is fixed at drag start, but a row can still get hidden
      // mid-drag (e.g. the playing row changes inside a collapsed group);
      // its empty rect at y=0 must not become a target.
      // A section's closing row has no height either, but is laid out.
      if (r.height === 0 && !(sectionEnd && el.getClientRects().length > 0)) return;
      bottom = r.bottom;
      const slot = this.slotRanks.get(i);
      const header = this.headerRanks.get(i);
      // The closing row's slot shares its edge with the slot of the row below:
      // half a pixel up, the section's end wins above that edge and the slot after it below.
      if (slot != null) slots.push({ rank: slot, y: sectionEnd ? r.top - 0.5 : r.top });
      if (header != null) {
        bands.push({
          el,
          rank: header,
          top: r.top + r.height / 4,
          bottom: r.bottom - r.height / 4,
        });
      }
    });
    if (this.endRank != null && bottom != null) slots.push({ rank: this.endRank, y: bottom });
    this.slots = slots;
    this.originOffset = this.measureOriginOffset(rows, rects, rootRect);
    this.headerBands = bands;
  }

  /** The origin mark's edge relative to the list root; scrolling moves both alike. */
  private measureOriginOffset(rows: HTMLElement[], rects: DOMRect[], rootRect: DOMRect) {
    const mark = this.originMark;
    if (!mark) return null;
    const n = rows.findIndex((el) => rowIndex(el) === mark.index);
    const r = rects[n];
    if (!r) return null;
    return {
      top: (mark.edge === "top" ? r.top : r.bottom) - rootRect.top,
      left: r.left - rootRect.left,
    };
  }

  private shiftDropSlots(dy: number) {
    if (dy === 0) return;
    for (const slot of this.slots) slot.y += dy;
    for (const band of this.headerBands) {
      band.top += dy;
      band.bottom += dy;
    }
  }

  private headerBandAt(clientY: number) {
    return this.headerBands.find((band) => band.top <= clientY && clientY <= band.bottom);
  }

  private nearestSlot(clientY: number) {
    let best: DropSlot | undefined;
    for (const slot of this.slots) {
      if (!best || Math.abs(clientY - slot.y) < Math.abs(clientY - best.y)) best = slot;
    }
    // Without any target, dropping leaves the block where it was.
    return best?.rank ?? this.origin;
  }

  /**
   * Hide selected rows with display:none (drops them from flex + gap), then
   * open exactly the measured block height among the remaining rows.
   */
  private applyRowShifts(insertAmong: number) {
    playlistRows(this.root).forEach((el) => {
      const i = rowIndex(el);
      if (this.isDragged(i)) {
        el.style.display = "none";
        el.style.transform = "";
        el.style.opacity = "";
        return;
      }
      const rank = this.restRanks[i] ?? 0;
      const y = rank >= insertAmong ? this.blockHeight : 0;
      el.style.display = "";
      el.style.opacity = "";
      el.style.transition = "transform 140ms ease";
      el.style.transform = y ? `translate3d(0, ${y}px, 0)` : "";
    });
  }
}

/** Shows the ghost with the block's label, or with the list of dragged rows. */
export function showDragGhost(overlay: HTMLElement, layout: DragLayout, x: number, y: number) {
  overlay.style.display = "flex";
  moveDragGhost(overlay, x, y);
  const single = overlay.querySelector("[data-overlay-single]") as HTMLElement | null;
  const multiHost = overlay.querySelector("[data-overlay-rows]") as HTMLElement | null;
  const label = layout.block.label;
  if (label) {
    if (multiHost) {
      multiHost.style.display = "none";
      multiHost.replaceChildren();
    }
    if (single) single.style.display = "flex";
    const titleEl = overlay.querySelector("[data-overlay-title]");
    const epEl = overlay.querySelector("[data-overlay-ep]");
    if (titleEl) titleEl.textContent = label.title;
    if (epEl) epEl.textContent = label.detail;
    return;
  }
  if (single) single.style.display = "none";
  if (!multiHost) return;
  multiHost.style.display = "flex";
  multiHost.replaceChildren();
  for (const item of layout.items) {
    if (!layout.block.ids.has(item.id)) continue;
    const row = document.createElement("div");
    row.className = "flex min-w-0 items-baseline gap-1.5";
    const title = document.createElement("span");
    title.className = "min-w-0 truncate text-sm font-medium";
    title.textContent = item.title;
    row.appendChild(title);
    if (item.episodeLabel) {
      const ep = document.createElement("span");
      ep.className = "shrink-0 font-mono text-xs font-semibold text-muted-foreground";
      ep.textContent = item.episodeLabel;
      row.appendChild(ep);
    }
    multiHost.appendChild(row);
  }
}

/**
 * Shows the cancel drop zone centered at the bottom of the visible part of the scroller
 * and returns its bounds for hit testing; it does not move during the drag.
 */
export function showCancelZone(zone: HTMLElement, scroller: HTMLElement) {
  const rect = scrollerRect(scroller);
  const left = Math.max(0, rect.left);
  const right = Math.min(window.innerWidth, rect.right);
  zone.style.left = `${(left + right) / 2}px`;
  zone.style.bottom = `${Math.max(0, window.innerHeight - rect.bottom) + 16}px`;
  zone.style.display = "flex";
  delete zone.dataset.over;
  return zone.getBoundingClientRect();
}

export function moveDragGhost(overlay: HTMLElement, x: number, y: number) {
  overlay.style.transform = `translate3d(${x + 8}px, ${y - 20}px, 0)`;
}

/**
 * The element that actually scrolls the list: the playlist root when it is a scroll container
 * (the narrow sheet, the wide column), otherwise the nearest overflowing ancestor or the page.
 * The playlist root counts even when it does not overflow, so that scrolling a short list
 * is a no-op instead of scrolling the page behind the narrow sheet.
 * Does not match Tailwind class names: "md:overflow-y-auto" is not "overflow-y-auto".
 */
export function findScroller(start: HTMLElement | null): HTMLElement {
  for (let el = start; el; el = el.parentElement) {
    const oy = window.getComputedStyle(el).overflowY;
    const scrolls = oy === "auto" || oy === "scroll" || oy === "overlay";
    if (!scrolls) continue;
    if (el.matches("[data-playlist-root]") || el.scrollHeight > el.clientHeight + 1) return el;
  }
  return (document.scrollingElement ?? document.documentElement) as HTMLElement;
}

export function isDocumentScroller(el: HTMLElement) {
  return (
    el === document.scrollingElement || el === document.documentElement || el === document.body
  );
}

/** The viewport area the scroller shows its content in. */
export function scrollerRect(el: HTMLElement) {
  if (!isDocumentScroller(el)) return el.getBoundingClientRect();
  return { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight };
}
