import { useCallback, useRef, type PointerEvent, type KeyboardEvent } from "react";
import { clamp } from "@/lib/player/format";
import { volumeIcon } from "@/lib/player/volume-icon";

export function VolumeControl({
  volume,
  muted,
  onChange,
  onToggleMute,
  orientation = "horizontal",
}: {
  volume: number;
  muted: boolean;
  onChange: (value: number) => void;
  onToggleMute: () => void;
  orientation?: "horizontal" | "vertical";
}) {
  const vertical = orientation === "vertical";
  const trackRef = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const shown = muted ? 0 : volume;

  const setFromPointer = useCallback(
    (event: PointerEvent<HTMLDivElement>) => {
      const el = trackRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const ratio = vertical
        ? (rect.bottom - event.clientY) / rect.height
        : (event.clientX - rect.left) / rect.width;
      onChange(clamp(ratio, 0, 1));
    },
    [onChange, vertical],
  );

  const Icon = volumeIcon(shown);

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    dragging.current = true;
    setFromPointer(event);
  };

  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!dragging.current) return;
    setFromPointer(event);
  };

  const onPointerUp = (event: PointerEvent<HTMLDivElement>) => {
    dragging.current = false;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const increase = event.key === "ArrowRight" || (vertical && event.key === "ArrowUp");
    const decrease = event.key === "ArrowLeft" || (vertical && event.key === "ArrowDown");
    if (increase) onChange(clamp(volume + 0.05, 0, 1));
    if (decrease) onChange(clamp(volume - 0.05, 0, 1));
  };

  if (vertical) {
    return (
      <div className="flex flex-col items-center gap-1 py-1">
        <span className="font-mono text-xs tabular-nums text-muted-foreground">
          {Math.round(shown * 100)}
        </span>
        <div
          ref={trackRef}
          className="seek-hit relative flex h-36 w-11 cursor-pointer justify-center"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          role="slider"
          tabIndex={0}
          aria-label="Volume"
          aria-orientation="vertical"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(shown * 100)}
          onKeyDown={onKeyDown}
        >
          <div className="relative h-full w-1 rounded-full bg-secondary">
            <div
              className="absolute inset-x-0 bottom-0 rounded-full bg-primary"
              style={{ height: `${shown * 100}%` }}
            />
            <div
              className="absolute left-1/2 size-3 -translate-x-1/2 translate-y-1/2 rounded-full bg-primary"
              style={{ bottom: `${shown * 100}%` }}
            />
          </div>
        </div>
        <button
          type="button"
          aria-label={muted ? "Unmute" : "Mute"}
          onClick={onToggleMute}
          className="inline-flex size-11 items-center justify-center rounded-full text-muted-foreground transition-[background-color,color] duration-150 hover:bg-secondary hover:text-foreground"
        >
          <Icon className="size-5" />
        </button>
      </div>
    );
  }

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
