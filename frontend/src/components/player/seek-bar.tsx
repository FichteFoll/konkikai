import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { formatTime } from "@/lib/player/format";
import { getDisplayPosition, usePlayerStore } from "@/lib/player/store";

/** Min gap between live seeks while dragging. ~33ms ≈ 30 Hz — fine on LAN/mpv. */
const LIVE_SEEK_MS = 40;

export function SeekBar({
  duration,
  status,
  showRemaining,
  onSeek,
  onToggleRemaining,
}: {
  duration: number;
  status: string;
  showRemaining: boolean;
  onSeek: (seconds: number) => void;
  onToggleRemaining: () => void;
}) {
  const base = usePlayerStore((s) => s.players[s.selectedPlayer]?.basePosition);
  const startedAt = usePlayerStore((s) => s.players[s.selectedPlayer]?.startedAt);

  const [pos, setPos] = useState(() => getDisplayPosition(usePlayerStore.getState()));
  const [scrub, setScrub] = useState<number | null>(null);
  const scrubbing = scrub !== null;

  const seekTimer = useRef<number | null>(null);
  /** Last value actually sent to the backend (floored seconds, matches API). */
  const lastSent = useRef<number | null>(null);
  const holdUntil = useRef(0);

  useEffect(() => {
    if (scrubbing || Date.now() < holdUntil.current) return;
    setPos(getDisplayPosition(usePlayerStore.getState()));
    if (status !== "Playing") return;
    const id = window.setInterval(() => {
      if (Date.now() < holdUntil.current) return;
      setPos(getDisplayPosition(usePlayerStore.getState()));
    }, 100);
    return () => window.clearInterval(id);
  }, [status, scrubbing, base, startedAt]);

  const dur = duration > 0 ? duration : 0;
  const display = scrubbing ? scrub! : pos;
  const remaining = Math.max(0, dur - display);

  const sendSeek = (seconds: number) => {
    const floored = Math.max(0, Math.floor(seconds));
    // Skip duplicate absolute seeks (same integer second already in flight / applied)
    if (lastSent.current === floored) return;
    lastSent.current = floored;
    onSeek(seconds);
  };

  const onScrub = (seconds: number) => {
    setScrub(seconds);
    if (seekTimer.current != null) window.clearTimeout(seekTimer.current);
    seekTimer.current = window.setTimeout(() => sendSeek(seconds), LIVE_SEEK_MS);
  };

  const onScrubEnd = (seconds: number) => {
    if (seekTimer.current != null) {
      window.clearTimeout(seekTimer.current);
      seekTimer.current = null;
    }
    const clamped = dur > 0 ? Math.min(dur, Math.max(0, seconds)) : Math.max(0, seconds);
    setPos(clamped);
    setScrub(null);
    holdUntil.current = Date.now() + 1000;
    // Only seek on release if this position was never sent while dragging
    sendSeek(clamped);
    // Allow the next interaction to re-send the same second if needed
    window.setTimeout(() => {
      lastSent.current = null;
    }, 1000);
  };

  return (
    <div className="flex flex-col gap-1.5">
      <input
        type="range"
        min={0}
        max={dur > 0 ? dur : 1}
        step={0.1}
        value={dur > 0 ? Math.min(display, dur) : 0}
        disabled={dur <= 0}
        onPointerDown={() => {
          lastSent.current = null;
          setScrub(display);
        }}
        onPointerUp={(e) => onScrubEnd(Number((e.target as HTMLInputElement).value))}
        onPointerCancel={() => {
          if (seekTimer.current != null) {
            window.clearTimeout(seekTimer.current);
            seekTimer.current = null;
          }
          setScrub(null);
        }}
        onChange={(e) => onScrub(Number(e.target.value))}
        className="w-full accent-[var(--playing)]"
        aria-label="Seek"
      />
      <div className="flex justify-between text-xs tabular-nums text-muted-foreground">
        <span>{formatTime(display)}</span>
        <button
          type="button"
          className={cn("hover:text-foreground", !dur && "opacity-50")}
          onClick={onToggleRemaining}
          disabled={!dur}
        >
          {showRemaining ? `−${formatTime(remaining)}` : formatTime(dur)}
        </button>
      </div>
    </div>
  );
}
