import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { formatTime } from "@/lib/player/format";
import { getDisplayPosition, usePlayerStore } from "@/lib/player/store";
import { useClock } from "@/lib/player/use-clock";

/** Min gap between live seeks while dragging. ~40ms — fine on LAN/mpv. */
const LIVE_SEEK_MS = 40;

export function SeekBar({
  showRemaining,
  onSeek,
  onToggleRemaining,
}: {
  showRemaining: boolean;
  onSeek: (seconds: number) => void;
  onToggleRemaining: () => void;
}) {
  const status = usePlayerStore(
    (s) => s.players[s.selectedPlayer]?.status ?? "Stopped",
  );
  const duration = usePlayerStore(
    (s) => s.players[s.selectedPlayer]?.duration ?? 0,
  );
  const base = usePlayerStore((s) => s.players[s.selectedPlayer]?.basePosition);
  const startedAt = usePlayerStore((s) => s.players[s.selectedPlayer]?.startedAt);

  const [scrub, setScrub] = useState<number | null>(null);
  const scrubbing = scrub !== null;

  const seekTimer = useRef<number | null>(null);
  /** Last value actually sent to the backend (floored seconds, matches API). */
  const lastSent = useRef<number | null>(null);
  const holdUntil = useRef(0);

  // 4 Hz is enough for mm:ss + range; avoids a 10 Hz React setState loop.
  const now = useClock(status === "Playing" && !scrubbing, 250);
  const playingPos = getDisplayPosition(usePlayerStore.getState(), now);
  const [heldPos, setHeldPos] = useState<number | null>(null);

  useEffect(() => {
    // After scrub release, pin the thumb briefly so a stale poll cannot yank it.
    if (Date.now() < holdUntil.current && heldPos != null) return;
    if (heldPos != null) setHeldPos(null);
  }, [now, base, startedAt, status, heldPos]);

  const pos =
    heldPos != null && Date.now() < holdUntil.current ? heldPos : playingPos;

  const dur = duration > 0 ? duration : 0;
  const display = scrubbing ? scrub! : pos;
  const remaining = Math.max(0, dur - display);

  const sendSeek = (seconds: number) => {
    const floored = Math.max(0, Math.floor(seconds));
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
    setHeldPos(clamped);
    setScrub(null);
    holdUntil.current = Date.now() + 1000;
    sendSeek(clamped);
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
