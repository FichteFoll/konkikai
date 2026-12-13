import { useEffect, useRef, useState } from "react";

function isOwnEntry(id: string) {
  return (history.state as { konkikaiLayer?: unknown } | null)?.konkikaiLayer === id;
}

/**
 * Lets the browser's back gesture or button close a layer instead of leaving the page,
 * by pushing a history entry while `open`.
 * Call it from a component that stays mounted while the layer is closed:
 * it acts on transitions of `open`, never in an effect cleanup,
 * because StrictMode's double effect run would otherwise push, go back and push again,
 * and the late `popstate` would close the layer right after opening it.
 */
export function useHistoryLayer(open: boolean, onClose: () => void) {
  // Unique per document: `history.state` survives reloads and tab restores,
  // and an entry left by an earlier document must not count as this layer's.
  const [id] = useState(() => Math.random().toString(36).slice(2));
  const close = useRef(onClose);
  close.current = onClose;
  const wasOpen = useRef(false);
  const closedByPop = useRef(false);
  /** `popstate` events caused by our own `history.back()`, which must not close the layer. */
  const ownBacks = useRef(0);

  useEffect(() => {
    const onPopState = () => {
      if (ownBacks.current > 0) {
        ownBacks.current -= 1;
        // Reopened before the back from the previous close arrived: the entry is gone now.
        if (wasOpen.current && !isOwnEntry(id)) history.pushState({ konkikaiLayer: id }, "");
        return;
      }
      if (!wasOpen.current || isOwnEntry(id)) return;
      closedByPop.current = true;
      close.current();
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [id]);

  useEffect(() => {
    if (open === wasOpen.current) return;
    wasOpen.current = open;
    if (open) {
      closedByPop.current = false;
      // While a back is pending, its `popstate` pushes the entry again.
      if (ownBacks.current === 0 && !isOwnEntry(id)) history.pushState({ konkikaiLayer: id }, "");
      return;
    }
    if (closedByPop.current) {
      closedByPop.current = false;
      return;
    }
    // A back that is still pending removes the entry already.
    if (ownBacks.current > 0 || !isOwnEntry(id)) return;
    ownBacks.current += 1;
    history.back();
  }, [open, id]);
}
