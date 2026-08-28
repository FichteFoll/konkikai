import { useCallback, useRef, type PointerEvent, type KeyboardEvent } from "react";
import { Volume2, VolumeX, Volume1 } from "lucide-react";
import { clamp } from "@/lib/player/format";

export function VolumeControl({
  volume,
  muted,
  onChange,
  onToggleMute,
}: {
  volume: number;
  muted: boolean;
  onChange: (value: number) => void;
  onToggleMute: () => void;
}) {
  const trackRef = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const shown = muted ? 0 : volume;

  const setFromClientX = useCallback(
    (clientX: number) => {
      const el = trackRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      onChange(clamp((clientX - rect.left) / rect.width, 0, 1));
    },
    [onChange],
  );

  const Icon = shown === 0 ? VolumeX : shown < 0.4 ? Volume1 : Volume2;

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    dragging.current = true;
    setFromClientX(event.clientX);
  };

  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!dragging.current) return;
    setFromClientX(event.clientX);
  };

  const onPointerUp = (event: PointerEvent<HTMLDivElement>) => {
    dragging.current = false;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "ArrowRight") onChange(clamp(volume + 0.05, 0, 1));
    if (event.key === "ArrowLeft") onChange(clamp(volume - 0.05, 0, 1));
  };

  return (
    <div className="flex items-center gap-2">
      <button
        type="button"
        aria-label={muted ? "Unmute" : "Mute"}
        onClick={onToggleMute}
        className="inline-flex size-11 items-center justify-center rounded-full text-muted-foreground transition-[background-color,color] duration-150 hover:bg-secondary hover:text-foreground"
      >
        <Icon className="size-5" />
      </button>
      <div
        ref={trackRef}
        className="seek-hit relative flex h-11 min-w-0 flex-1 cursor-pointer items-center"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        role="slider"
        tabIndex={0}
        aria-label="Volume"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(shown * 100)}
        onKeyDown={onKeyDown}
      >
        <div className="relative h-1 w-full rounded-full bg-secondary">
          <div
            className="absolute inset-y-0 left-0 rounded-full bg-primary"
            style={{ width: `${shown * 100}%` }}
          />
          <div
            className="absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary"
            style={{ left: `${shown * 100}%` }}
          />
        </div>
      </div>
      <span className="w-8 text-right font-mono text-xs tabular-nums text-muted-foreground">
        {Math.round(shown * 100)}
      </span>
    </div>
  );
}
