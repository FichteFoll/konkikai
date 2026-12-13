import { useEffect, useState, type RefObject } from "react";
import { findScroller } from "@/components/player/playlist/drag-layout";
import { visibleArea } from "@/components/player/playlist/use-follow-current-row";
import { currentRowDirection } from "@/lib/player/current-row";
import { usePlayerStore } from "@/lib/player/store";

type Direction = ReturnType<typeof currentRowDirection>;

function measureDirection(root: HTMLElement): Direction {
  const row = root.querySelector<HTMLElement>('li[aria-current="true"]');
  if (!row || row.getClientRects().length === 0) return null;
  return currentRowDirection(row.getBoundingClientRect(), visibleArea(root, findScroller(root)));
}

/**
 * Where the current playlist row lies relative to the visible area of the playlist
 * that contains `anchor`: `"up"` or `"down"` while it is completely scrolled out,
 * otherwise `null`.
 */
export function useCurrentRowDirection(anchor: RefObject<HTMLElement | null>): Direction {
  const currentId = usePlayerStore((s) => s.playlist[s.currentIndex]?.id);
  const [direction, setDirection] = useState<Direction>(null);

  // Re-subscribing on `currentId` re-evaluates when the current item changes.
  useEffect(() => {
    const root = anchor.current?.closest<HTMLElement>("[data-playlist-root]");
    if (!root) return;
    let frame = 0;
    const schedule = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        setDirection(measureDirection(root));
      });
    };

    // Capturing on `document` sees the scrolls of whichever element scrolls the list:
    // the page on a narrow host, the playlist root everywhere else (sheet, wide column).
    document.addEventListener("scroll", schedule, { capture: true, passive: true });
    window.addEventListener("resize", schedule);
    const resizes = new ResizeObserver(schedule);
    resizes.observe(root);
    // A root that scrolls itself keeps its size when rows above the current one
    // are added, removed or collapsed, and no scroll event fires either.
    const mutations = new MutationObserver(schedule);
    mutations.observe(root, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["aria-current", "class", "hidden"],
    });
    schedule();

    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("scroll", schedule, true);
      window.removeEventListener("resize", schedule);
      resizes.disconnect();
      mutations.disconnect();
    };
  }, [anchor, currentId]);

  return direction;
}
