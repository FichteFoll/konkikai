import { useCallback, useRef, useState, type PointerEvent, type KeyboardEvent } from "react";
import { cn } from "@/lib/utils";
import { clamp, formatTime } from "@/lib/player/format";

export function SeekBar({
  position,
  duration,
  onSeek,
  showRemaining,
  onToggleRemaining,
}: {
  position: number;
  duration: number;
  onSeek: (seconds: number) => void;
  showRemaining: boolean;
  onToggleRemaining: () => void;
}) {
  const trackRef = useRef<HTMLDivElement>(null);
  const [scrub, setScrub] = useState<number | null>(null);
  const dragging = useRef(false);

  const value = scrub ?? position;
  const ratio = duration > 0 ? clamp(value / duration, 0, 1) : 0;

  const positionFromEvent = useCallback(
    (clientX: number) => {
      const el = trackRef.current;
      if (!el || duration <= 0) return 0;
      const rect = el.getBoundingClientRect();
      const next = ((clientX - rect.left) / rect.width) * duration;
      return clamp(next, 0, duration);
    },
    [duration],
  );

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    dragging.current = true;
    const next = positionFromEvent(event.clientX);
    setScrub(next);
  };

  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!dragging.current) return;
    setScrub(positionFromEvent(event.clientX));
  };

  const endDrag = (event: PointerEvent<HTMLDivElement>) => {
    if (!dragging.current) return;
    dragging.current = false;
    const next = positionFromEvent(event.clientX);
    setScrub(null);
    onSeek(next);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "ArrowRight") onSeek(Math.min(duration, position + 5));
    if (event.key === "ArrowLeft") onSeek(Math.max(0, position - 5));
  };

  return (
    <div className="w-full">
      <div
        ref={trackRef}
        className="seek-hit relative flex h-11 cursor-pointer items-center"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        role="slider"
        tabIndex={0}
        aria-valuemin={0}
        aria-valuemax={Math.floor(duration)}
        aria-valuenow={Math.floor(value)}
        aria-valuetext={formatTime(value)}
        aria-label="Seek"
        onKeyDown={onKeyDown}
      >
        <div
          className={cn(
            "relative h-1 w-full rounded-full bg-secondary transition-[height] duration-150",
            scrub !== null && "h-1.5",
          )}
        >
          <div
            className="absolute inset-y-0 left-0 rounded-full bg-primary"
            style={{ width: `${ratio * 100}%` }}
          />
          <div
            className="absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary shadow-[var(--shadow-border)] transition-[transform] duration-150"
            style={{ left: `${ratio * 100}%` }}
          />
        </div>
      </div>
      <div className="-mt-1 flex items-center justify-between font-mono text-xs tabular-nums text-muted-foreground">
        <span>{formatTime(value)}</span>
        <button
          type="button"
          className="min-h-11 px-1 text-right"
          onClick={onToggleRemaining}
          aria-label="Toggle remaining time"
        >
          {showRemaining ? `−${formatTime(Math.max(0, duration - value))}` : formatTime(duration)}
        </button>
      </div>
    </div>
  );
}
