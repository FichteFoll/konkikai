import { useEffect, useLayoutEffect, useRef, useState } from "react";

/** Distance from the end that still counts as "at the end" (fractional scrollTop on HiDPI). */
const SLACK_PX = 8;

/**
 * Keeps a scroll container pinned to its end while the user has not scrolled away,
 * like a terminal. Re-pins when `content` changes and when the container resizes,
 * e.g. when cards above it finish loading and shrink it after the first render.
 *
 * While the browser window is being resized we do nothing: continuous
 * ResizeObserver → scrollTop writes were fighting the compositor and could
 * leave Chromium in a state where further window drags only moved a few pixels.
 * After resize settles, one pin runs.
 *
 * Returns a callback ref for the scroll container.
 */
export function useStickToBottom<T extends HTMLElement>(content: unknown) {
  const [el, setEl] = useState<T | null>(null);
  const stuck = useRef(true);
  const lastHeight = useRef(-1);
  const windowResizing = useRef(false);

  useEffect(() => {
    if (!el) return;
    stuck.current = true;
    lastHeight.current = -1;

    let raf = 0;
    let resizeEndTimer = 0;

    const pinNow = () => {
      if (!stuck.current || windowResizing.current) return;
      const h = el.scrollHeight;
      if (h === lastHeight.current && el.scrollTop + el.clientHeight >= h - SLACK_PX) {
        return;
      }
      lastHeight.current = h;
      el.scrollTop = h;
    };
    const pin = () => {
      if (windowResizing.current) return;
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        pinNow();
      });
    };

    const onWindowResize = () => {
      windowResizing.current = true;
      if (raf) {
        cancelAnimationFrame(raf);
        raf = 0;
      }
      window.clearTimeout(resizeEndTimer);
      resizeEndTimer = window.setTimeout(() => {
        windowResizing.current = false;
        pinNow();
      }, 120);
    };

    const onScroll = () => {
      stuck.current = el.scrollHeight - el.scrollTop - el.clientHeight <= SLACK_PX;
    };

    el.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onWindowResize, { passive: true });
    const resizeObserver = new ResizeObserver(pin);
    resizeObserver.observe(el);
    pinNow();

    return () => {
      el.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onWindowResize);
      resizeObserver.disconnect();
      if (raf) cancelAnimationFrame(raf);
      window.clearTimeout(resizeEndTimer);
    };
  }, [el]);

  useLayoutEffect(() => {
    if (el && stuck.current && !windowResizing.current) {
      lastHeight.current = el.scrollHeight;
      el.scrollTop = el.scrollHeight;
    }
  }, [el, content]);

  return setEl;
}
