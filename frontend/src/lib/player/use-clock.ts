import { useEffect, useState } from "react";

/**
 * Low-frequency clock for interpolating playback position in the UI.
 * 4 Hz is enough for a seek bar; rAF (60 Hz) was burning Chromium CPU.
 */
export function useClock(active: boolean, intervalMs = 250): number {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [active, intervalMs]);

  return now;
}
