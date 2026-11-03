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
};

type DropSlot = { rank: number; y: number };

function playlistRows(root: HTMLElement) {
  return root.querySelectorAll<HTMLElement>("[data-playlist-index]");
}

function rowIndex(el: HTMLElement) {
  return Number(el.dataset.playlistIndex);
}

/**
 * The list's DOM during a drag: the dragged rows are taken out of flow and
 * a gap of their height opens at the drop slot nearest to the pointer.
 * Styles are set directly, so a drag does not re-render the list.
 */
export class DragLayout {
  /** Drop position as an index among the rows that are not dragged. */
  insert: number;
  private slots: DropSlot[] = [];
  private unselectedCount = 0;
  private readonly blockHeight: number;

  constructor(
    private readonly root: HTMLElement,
    readonly items: MediaItem[],
    readonly block: DragBlock,
    clientY: number,
  ) {
    // Measure real block size while rows are still fully laid out
    this.blockHeight = this.measureBlockHeight();
    // Hide selected (display:none → no flex gap ghosts), pack unselected, open gap
    this.applyRowShifts(0);
    this.cacheDropSlots();
    this.insert = this.nearestSlot(clientY);
    this.applyRowShifts(this.insert);
  }

  /** Dragged ids in playlist order. */
  draggedIds() {
    return this.items.filter((i) => this.block.ids.has(i.id)).map((i) => i.id);
  }

  /** Moves the gap to the slot nearest to the pointer. */
  update(clientY: number) {
    const next = this.nearestSlot(clientY);
    if (next === this.insert) return;
    this.insert = next;
    this.applyRowShifts(next);
  }

  /** Re-measures the slots after the list scrolled under the pointer. */
  refresh(clientY: number) {
    this.cacheDropSlots();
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
    });
  }

  private isDragged(index: number) {
    return this.block.ids.has(this.items[index]?.id ?? "");
  }

  /**
   * Pixel height freed in the list when the selection is taken out of flow.
   * Measured as a real before/after layout delta so flex gap, borders, and
   * subpixels are exact (summing heights + (n-1)×gap under-counts by ~1 gap).
   */
  private measureBlockHeight() {
    if (this.block.ids.size === 0) return 0;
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
   * Drop slots: the top edge of each unselected row the block may
   * drop in front of, and the bottom of the list. The slot nearest to the
   * pointer wins, so that a block that must not enter a section switches
   * from in front of it to behind it at its middle.
   * Measured with transforms cleared so the open gap does not skew targets.
   */
  private cacheDropSlots() {
    const slots: DropSlot[] = [];
    // Rank counts collapsed rows too, as it is an index among all unselected rows.
    let rank = 0;
    let bottom: number | null = null;
    playlistRows(this.root).forEach((el) => {
      const i = rowIndex(el);
      if (this.isDragged(i)) return;
      const prevT = el.style.transform;
      el.style.transform = "";
      const r = el.getBoundingClientRect();
      if (r.height > 0) {
        if (this.block.canDropBefore?.(i) ?? true) slots.push({ rank, y: r.top });
        bottom = r.bottom;
      }
      el.style.transform = prevT;
      rank += 1;
    });
    if (bottom != null) slots.push({ rank, y: bottom });
    this.slots = slots;
    this.unselectedCount = rank;
  }

  private nearestSlot(clientY: number) {
    let best: DropSlot | undefined;
    for (const slot of this.slots) {
      if (!best || Math.abs(clientY - slot.y) < Math.abs(clientY - best.y)) best = slot;
    }
    return best?.rank ?? this.unselectedCount;
  }

  /**
   * Hide selected rows with display:none (drops them from flex + gap), then
   * open exactly the measured block height among the remaining rows.
   */
  private applyRowShifts(insertAmong: number) {
    let keptRank = 0;
    const ranks: number[] = [];
    for (let i = 0; i < this.items.length; i++) {
      if (this.isDragged(i)) ranks[i] = -1;
      else {
        ranks[i] = keptRank;
        keptRank += 1;
      }
    }
    playlistRows(this.root).forEach((el) => {
      const i = rowIndex(el);
      if (this.isDragged(i)) {
        el.style.display = "none";
        el.style.transform = "";
        el.style.opacity = "";
        return;
      }
      const rank = ranks[i] ?? 0;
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

export function moveDragGhost(overlay: HTMLElement, x: number, y: number) {
  overlay.style.transform = `translate3d(${x + 8}px, ${y - 20}px, 0)`;
}

/**
 * The element that actually scrolls the list (column on md+, page on mobile).
 * Does not match Tailwind class names — "md:overflow-y-auto" ≠ "overflow-y-auto".
 */
export function findScroller(start: HTMLElement | null): HTMLElement {
  for (let el = start; el; el = el.parentElement) {
    const oy = window.getComputedStyle(el).overflowY;
    if (
      (oy === "auto" || oy === "scroll" || oy === "overlay") &&
      el.scrollHeight > el.clientHeight + 1
    ) {
      return el;
    }
  }
  return (document.scrollingElement ?? document.documentElement) as HTMLElement;
}
