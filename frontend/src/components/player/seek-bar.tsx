import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { chapterLabel } from "@/lib/player/chapters";
import { formatTime } from "@/lib/player/format";
import { getDisplayPosition } from "@/lib/player/player-runtime";
import { usePlayerStore } from "@/lib/player/store";
import { useClock } from "@/lib/player/use-clock";

/** Pause in the drag after which a live seek is sent; each movement restarts it. */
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
  const status = usePlayerStore((s) => s.playback.status);
  const duration = usePlayerStore((s) => s.playback.duration);
  const base = usePlayerStore((s) => s.playback.basePosition);
  const startedAt = usePlayerStore((s) => s.playback.startedAt);
  const chapters = usePlayerStore((s) => s.chapters);

  const [scrub, setScrub] = useState<number | null>(null);
  const scrubbing = scrub !== null;

  const seekTimer = useRef<number | null>(null);
  /** Last value actually sent to the backend (floored seconds, matches API). */
  const lastSent = useRef<number | null>(null);
  const holdUntil = useRef(0);
  /**
   * Whether a pointer or key went down on the bar. Changes outside such an interaction
   * are dropped: Firefox fires `input` events when it restores the saved value of a
   * reloaded tab, which would seek to the position the tab was left at.
   */
  const interacting = useRef(false);

  // 4 Hz is enough for mm:ss + thumb; avoids a 10 Hz React setState loop.
  const now = useClock(status === "Playing" && !scrubbing, 250);
  const playingPos = getDisplayPosition(usePlayerStore.getState(), now);
  const [heldPos, setHeldPos] = useState<number | null>(null);

  useEffect(() => {
    // After scrub release, pin the thumb briefly so a stale poll cannot yank it.
    if (Date.now() < holdUntil.current && heldPos != null) return;
    if (heldPos != null) setHeldPos(null);
  }, [now, base, startedAt, status, heldPos]);

  const pos = heldPos != null && Date.now() < holdUntil.current ? heldPos : playingPos;

  const dur = duration > 0 ? duration : 0;
  const display = scrubbing ? scrub! : pos;
  const remaining = Math.max(0, dur - display);
  const progressPct = dur > 0 ? Math.min(100, Math.max(0, (display / dur) * 100)) : 0;

  const sendSeek = (seconds: number) => {
    const floored = Math.max(0, Math.floor(seconds));
    if (lastSent.current === floored) return;
    lastSent.current = floored;
    onSeek(seconds);
  };

  const onScrub = (seconds: number) => {
    if (!interacting.current) return;
    setScrub(seconds);
    if (seekTimer.current != null) window.clearTimeout(seekTimer.current);
    seekTimer.current = window.setTimeout(() => sendSeek(seconds), LIVE_SEEK_MS);
  };

  const onScrubEnd = (seconds: number) => {
    if (!interacting.current) return;
    interacting.current = false;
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

  // Interior markers only (t≈0 / EOF sit on the bar ends).
  const markers = dur > 0 ? chapters.filter((c) => c.time > 0.15 && c.time < dur - 0.15) : [];

  return (
    <div className="flex flex-col gap-1.5">
      <div className="relative h-5 w-full">
        {/* Custom track: progress (native track is transparent). */}
        <div
          className="pointer-events-none absolute inset-x-0 top-1/2 h-1.5 -translate-y-1/2 overflow-hidden rounded-full bg-border"
          aria-hidden
        >
          <div
            className="absolute inset-y-0 left-0 rounded-full bg-foreground"
            style={{ width: `${progressPct}%` }}
          />
        </div>
        {/* Outside the track, which clips its content, so the ticks can be taller than it. */}
        <div className="pointer-events-none absolute inset-0" aria-hidden>
          {markers.map((c) => {
            const pct = Math.min(100, Math.max(0, (c.time / dur) * 100));
            return (
              <span
                key={`${c.index}-${c.time}`}
                title={chapterLabel(c)}
                className="seek-chapter-tick"
                style={{ left: `${pct}%` }}
              />
            );
          })}
        </div>
        <input
          type="range"
          min={0}
          max={dur > 0 ? dur : 1}
          step={0.1}
          value={dur > 0 ? Math.min(display, dur) : 0}
          disabled={dur <= 0}
          // Keeps Firefox from saving the value and restoring it on reload.
          autoComplete="off"
          onPointerDown={() => {
            interacting.current = true;
            lastSent.current = null;
            setScrub(display);
          }}
          onPointerUp={(e) => onScrubEnd(Number((e.target as HTMLInputElement).value))}
          onKeyDown={() => {
            interacting.current = true;
          }}
          onKeyUp={() => {
            interacting.current = false;
          }}
          onPointerCancel={() => {
            interacting.current = false;
            if (seekTimer.current != null) {
              window.clearTimeout(seekTimer.current);
              seekTimer.current = null;
            }
            setScrub(null);
          }}
          onChange={(e) => onScrub(Number(e.target.value))}
          className="seek-range seek-hit absolute inset-0 z-[1] w-full"
          aria-label="Seek"
        />
      </div>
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
