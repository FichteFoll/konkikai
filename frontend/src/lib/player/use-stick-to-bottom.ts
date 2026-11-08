import { useEffect, useLayoutEffect, useRef, useState } from "react";

/** Distance from the end that still counts as "at the end" (fractional scrollTop on HiDPI). */
const SLACK_PX = 8;

/**
 * Keeps a scroll container pinned to its end while the user has not scrolled away,
 * like a terminal. Re-pins when `content` changes and when the container resizes,
 * e.g. when cards above it finish loading and shrink it after the first render.
 *
 * ResizeObserver callbacks are coalesced to one rAF so continuous window resize
 * does not force layout on every observation (Chromium app window drag).
 *
 * Returns a callback ref for the scroll container.
 */
export function useStickToBottom<T extends HTMLElement>(content: unknown) {
  const [el, setEl] = useState<T | null>(null);
  const stuck = useRef(true);
  const lastHeight = useRef(-1);

  useEffect(() => {
    if (!el) return;
    stuck.current = true;
    lastHeight.current = -1;

    let raf = 0;
    const pinNow = () => {
      if (!stuck.current) return;
      const h = el.scrollHeight;
      // Skip no-op writes — ResizeObserver can fire when only width changed.
      if (h === lastHeight.current && el.scrollTop + el.clientHeight >= h - SLACK_PX) {
        return;
      }
      lastHeight.current = h;
      el.scrollTop = h;
    };
    const pin = () => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        pinNow();
      });
    };
    const onScroll = () => {
      stuck.current = el.scrollHeight - el.scrollTop - el.clientHeight <= SLACK_PX;
    };

    el.addEventListener("scroll", onScroll, { passive: true });
    const resizeObserver = new ResizeObserver(pin);
    resizeObserver.observe(el);
    pinNow();

    return () => {
      el.removeEventListener("scroll", onScroll);
      resizeObserver.disconnect();
      if (raf) cancelAnimationFrame(raf);
    };
  }, [el]);

  useLayoutEffect(() => {
    if (el && stuck.current) {
      lastHeight.current = el.scrollHeight;
      el.scrollTop = el.scrollHeight;
    }
  }, [el, content]);

  return setEl;
}
