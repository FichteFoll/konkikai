import { useRef, useState, type ReactNode } from "react";
import { Pause, Play, SkipBack, SkipForward, RotateCcw, RotateCw } from "lucide-react";
import { cn } from "@/lib/utils";
import { vibrate } from "@/lib/player/feedback";
import type { PlaybackStatus } from "@/lib/player/types";

const LONG_PRESS_MS = 450;

/** Circumference for r=15.5 in a 36×36 viewBox — used for stroke-dash progress. */
const RING_R = 15.5;
const RING_C = 2 * Math.PI * RING_R;

function TransportButton({
  label,
  onClick,
  onLongPress,
  longPressHint,
  children,
  large,
  primary,
  disabled,
}: {
  label: string;
  onClick: () => void;
  /** When set, a hold fires this instead of onClick (click suppressed after hold). */
  onLongPress?: () => void;
  /** Tooltip text naming what the hold does. */
  longPressHint?: string;
  children: ReactNode;
  large?: boolean;
  primary?: boolean;
  disabled?: boolean;
}) {
  const timerRef = useRef<number | null>(null);
  const longFiredRef = useRef(false);
  const [ringKey, setRingKey] = useState(0);
  const [showRing, setShowRing] = useState(false);

  const clearTimer = () => {
    if (timerRef.current != null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    setShowRing(false);
  };

  const button = (
    <button
      type="button"
      aria-label={label}
      title={onLongPress && longPressHint ? `${label} (hold: ${longPressHint})` : label}
      disabled={disabled}
      className={cn(
        "relative z-[1] inline-flex items-center justify-center rounded-full transition-[background-color,transform,opacity] duration-150 ease-out active:not-disabled:scale-[0.96] disabled:opacity-35",
        large ? "size-16" : "size-12",
        primary
          ? "bg-primary text-primary-foreground"
          : "bg-secondary text-foreground hover:bg-secondary/80",
      )}
      onPointerDown={(e) => {
        if (disabled || e.button !== 0 || !onLongPress) return;
        longFiredRef.current = false;
        if (timerRef.current != null) {
          window.clearTimeout(timerRef.current);
          timerRef.current = null;
        }
        setRingKey((k) => k + 1);
        setShowRing(true);
        timerRef.current = window.setTimeout(() => {
          timerRef.current = null;
          longFiredRef.current = true;
          setShowRing(false);
          onLongPress();
          vibrate(12);
        }, LONG_PRESS_MS);
      }}
      onPointerUp={clearTimer}
      onPointerLeave={clearTimer}
      onPointerCancel={clearTimer}
      onClick={() => {
        if (longFiredRef.current) {
          longFiredRef.current = false;
          return;
        }
        onClick();
      }}
    >
      {children}
    </button>
  );

  if (!onLongPress) return button;

  // Ring sits outside the button so a covering finger still leaves the arc visible.
  return (
    <span className="relative inline-flex shrink-0 items-center justify-center">
      {showRing ? (
        <svg
          key={ringKey}
          className="pointer-events-none absolute left-1/2 top-1/2 z-0 size-[calc(100%+10px)] -translate-x-1/2 -translate-y-1/2"
          viewBox="0 0 36 36"
          aria-hidden
        >
          <circle
            cx="18"
            cy="18"
            r={RING_R}
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            className="text-foreground/15"
          />
          <circle
            cx="18"
            cy="18"
            r={RING_R}
            fill="none"
            stroke="var(--playing)"
            strokeWidth="2.25"
            strokeLinecap="round"
            strokeDasharray={RING_C}
            strokeDashoffset={RING_C}
            transform="rotate(-90 18 18)"
            style={{
              animation: `transport-long-press-ring ${LONG_PRESS_MS}ms linear forwards`,
            }}
          />
        </svg>
      ) : null}
      {button}
    </span>
  );
}

export function Transport({
  status,
  skipSeconds,
  disabled,
  previousLabel = "Previous",
  nextLabel = "Next",
  onPlayPause,
  onPrevious,
  onNext,
  onPlaylistPrevious,
  onPlaylistNext,
  onSkipBack,
  onSkipForward,
}: {
  status: PlaybackStatus;
  skipSeconds: number;
  disabled?: boolean;
  previousLabel?: string;
  nextLabel?: string;
  onPlayPause: () => void;
  onPrevious: () => void;
  onNext: () => void;
  /** Long-press: always previous playlist item. */
  onPlaylistPrevious?: () => void;
  /** Long-press: always next playlist item. */
  onPlaylistNext?: () => void;
  onSkipBack: () => void;
  onSkipForward: () => void;
}) {
  const playing = status === "Playing";

  return (
    <div className="flex items-center justify-center gap-2 sm:gap-3">
      <TransportButton
        label={previousLabel}
        onClick={onPrevious}
        onLongPress={onPlaylistPrevious}
        longPressHint="previous playlist item"
        disabled={disabled}
      >
        <SkipBack className="size-5" fill="currentColor" />
      </TransportButton>
      <TransportButton
        label={`Skip back ${skipSeconds} seconds`}
        onClick={onSkipBack}
        disabled={disabled}
      >
        <span className="relative inline-flex items-center justify-center">
          <RotateCcw className="size-5" />
          <span className="skip-label">{skipSeconds}</span>
        </span>
      </TransportButton>
      <TransportButton
        label={playing ? "Pause" : "Play"}
        onClick={onPlayPause}
        disabled={disabled}
        large
        primary
      >
        <span className="relative size-7">
          <Pause
            className={cn(
              "absolute inset-0 size-7 transition-[opacity,transform,filter] duration-200 ease-[cubic-bezier(0.2,0,0,1)]",
              playing ? "scale-100 opacity-100 blur-none" : "scale-[0.25] opacity-0 blur-[4px]",
            )}
            fill="currentColor"
          />
          <Play
            className={cn(
              "absolute inset-0 size-7 translate-x-px transition-[opacity,transform,filter] duration-200 ease-[cubic-bezier(0.2,0,0,1)]",
              playing ? "scale-[0.25] opacity-0 blur-[4px]" : "scale-100 opacity-100 blur-none",
            )}
            fill="currentColor"
          />
        </span>
      </TransportButton>
      <TransportButton
        label={`Skip forward ${skipSeconds} seconds`}
        onClick={onSkipForward}
        disabled={disabled}
      >
        <span className="relative inline-flex items-center justify-center">
          <RotateCw className="size-5" />
          <span className="skip-label">{skipSeconds}</span>
        </span>
      </TransportButton>
      <TransportButton
        label={nextLabel}
        onClick={onNext}
        onLongPress={onPlaylistNext}
        longPressHint="next playlist item"
        disabled={disabled}
      >
        <SkipForward className="size-5" fill="currentColor" />
      </TransportButton>
    </div>
  );
}
