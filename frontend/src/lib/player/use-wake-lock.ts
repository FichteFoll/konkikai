import { useEffect, useRef } from "react";

/**
 * Screen Wake Lock API requires a secure context (HTTPS or localhost).
 * On plain http://192.168.x.x it is unavailable — the hook no-ops and
 * settings can surface that fact via isWakeLockSupported().
 */
export function isWakeLockSupported() {
  return (
    typeof navigator !== "undefined" &&
    "wakeLock" in navigator &&
    typeof window !== "undefined" &&
    window.isSecureContext === true
  );
}

export function useWakeLock(enabled: boolean) {
  const sentinelRef = useRef<WakeLockSentinel | null>(null);

  useEffect(() => {
    if (!enabled || !isWakeLockSupported()) {
      void sentinelRef.current?.release().catch(() => undefined);
      sentinelRef.current = null;
      return;
    }

    let cancelled = false;

    const request = async () => {
      try {
        const sentinel = await navigator.wakeLock.request("screen");
        if (cancelled) {
          void sentinel.release();
          return;
        }
        sentinelRef.current = sentinel;
        sentinel.addEventListener("release", () => {
          if (sentinelRef.current === sentinel) sentinelRef.current = null;
        });
      } catch (err) {
        console.warn("[wakeLock] request failed:", err);
      }
    };

    void request();

    const onVis = () => {
      if (document.visibilityState === "visible" && enabled) void request();
    };
    document.addEventListener("visibilitychange", onVis);

    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", onVis);
      void sentinelRef.current?.release().catch(() => undefined);
      sentinelRef.current = null;
    };
  }, [enabled]);
}
