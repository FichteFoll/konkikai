import { useEffect, useState } from "react";

/**
 * Low-frequency clock for interpolating playback position in the UI.
 *
 * Visible tabs are not throttled, so a plain setTimeout chain at intervalMs
 * is reliable there and wakes up far less often than a rAF loop.
 * While the page is hidden no timer runs at all; becoming visible again
 * (or focus / pageshow) emits right away and re-arms the chain.
 */
export function useClock(active: boolean, intervalMs = 250): number {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!active) return;

    let timer = 0;

    const disarm = () => {
      window.clearTimeout(timer);
      timer = 0;
    };

    const tick = () => {
      setNow(Date.now());
      timer = window.setTimeout(tick, intervalMs);
    };

    const resume = () => {
      disarm();
      if (document.visibilityState === "hidden") return;
      tick();
    };

    resume();

    document.addEventListener("visibilitychange", resume);
    window.addEventListener("focus", resume);
    window.addEventListener("pageshow", resume);

    return () => {
      disarm();
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("focus", resume);
      window.removeEventListener("pageshow", resume);
    };
  }, [active, intervalMs]);

  return now;
}
