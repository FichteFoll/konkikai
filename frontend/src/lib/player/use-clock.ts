import { useEffect, useState } from "react";

/**
 * Low-frequency clock for interpolating playback position in the UI.
 *
 * Uses rAF (throttled to intervalMs) while the tab is visible — more reliable
 * than setInterval alone, which Chromium can throttle or stall on long-lived
 * desktop tabs. Falls back to a slow interval while hidden.
 */
export function useClock(active: boolean, intervalMs = 250): number {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!active) return;

    let alive = true;
    let raf = 0;
    let intervalId = 0;
    let lastEmit = 0;

    const emit = () => {
      if (!alive) return;
      const t = Date.now();
      if (t - lastEmit < intervalMs * 0.8) return;
      lastEmit = t;
      setNow(t);
    };

    const armRaf = () => {
      if (raf) cancelAnimationFrame(raf);
      const loop = () => {
        raf = requestAnimationFrame(loop);
        if (typeof document !== "undefined" && document.visibilityState === "hidden") {
          return;
        }
        emit();
      };
      raf = requestAnimationFrame(loop);
    };

    const onResume = () => {
      if (document.visibilityState === "hidden") return;
      lastEmit = 0;
      emit();
      armRaf();
    };

    emit();
    armRaf();
    // Hidden-tab fallback (rAF is paused when backgrounded).
    intervalId = window.setInterval(emit, Math.max(intervalMs, 1000));

    document.addEventListener("visibilitychange", onResume);
    window.addEventListener("focus", onResume);
    window.addEventListener("pageshow", onResume);

    return () => {
      alive = false;
      if (raf) cancelAnimationFrame(raf);
      if (intervalId) window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", onResume);
      window.removeEventListener("focus", onResume);
      window.removeEventListener("pageshow", onResume);
    };
  }, [active, intervalMs]);

  return now;
}
