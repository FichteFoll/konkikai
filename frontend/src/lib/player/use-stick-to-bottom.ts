import { useEffect, useLayoutEffect, useRef, useState } from "react";

/** Distance from the end that still counts as "at the end" (fractional scrollTop on HiDPI). */
const SLACK_PX = 8;

/**
 * Keeps a scroll container pinned to its end while the user has not scrolled away,
 * like a terminal. Re-pins when `content` changes and when the container resizes,
 * e.g. when cards above it finish loading and shrink it after the first render.
 *
 * Returns a callback ref for the scroll container.
 */
export function useStickToBottom<T extends HTMLElement>(content: unknown) {
  const [el, setEl] = useState<T | null>(null);
  const stuck = useRef(true);

  useEffect(() => {
    if (!el) return;
    stuck.current = true;

    const pin = () => {
      if (stuck.current) el.scrollTop = el.scrollHeight;
    };
    const onScroll = () => {
      stuck.current = el.scrollHeight - el.scrollTop - el.clientHeight <= SLACK_PX;
    };

    el.addEventListener("scroll", onScroll, { passive: true });
    const resizeObserver = new ResizeObserver(pin);
    resizeObserver.observe(el);
    pin();

    return () => {
      el.removeEventListener("scroll", onScroll);
      resizeObserver.disconnect();
    };
  }, [el]);

  useLayoutEffect(() => {
    if (el && stuck.current) el.scrollTop = el.scrollHeight;
  }, [el, content]);

  return setEl;
}
