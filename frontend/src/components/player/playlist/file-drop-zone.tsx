import type { Ref } from "react";

/**
 * Outline of the playlist section while files are dragged over the page;
 * its shadow dims the rest of the page. Shown and placed via the DOM
 * by `usePlaylistFileDrop`.
 */
export function FileDropZone({ ref }: { ref: Ref<HTMLDivElement> }) {
  return (
    <div
      ref={ref}
      className="pointer-events-none fixed z-[98] hidden rounded-lg border-2 border-dashed border-[var(--playing)] shadow-[0_0_0_100vmax_rgb(0_0_0/0.45)]"
      aria-hidden
    />
  );
}
