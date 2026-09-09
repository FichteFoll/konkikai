import type { ReactNode } from "react";
import { Pause, Play, SkipBack, SkipForward, RotateCcw, RotateCw } from "lucide-react";
import { cn } from "@/lib/utils";
import type { PlaybackStatus } from "@/lib/player/types";

function TransportButton({
  label,
  onClick,
  children,
  large,
  primary,
  disabled,
}: {
  label: string;
  onClick: () => void;
  children: ReactNode;
  large?: boolean;
  primary?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "inline-flex items-center justify-center rounded-full transition-[background-color,transform,opacity] duration-150 ease-out active:not-disabled:scale-[0.96] disabled:opacity-35",
        large ? "size-16" : "size-12",
        primary
          ? "bg-primary text-primary-foreground"
          : "bg-secondary text-foreground hover:bg-secondary/80",
      )}
    >
      {children}
    </button>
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
  onSkipBack: () => void;
  onSkipForward: () => void;
}) {
  const playing = status === "Playing";

  return (
    <div className="flex items-center justify-center gap-2 sm:gap-3">
      <TransportButton label={previousLabel} onClick={onPrevious} disabled={disabled}>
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
      <TransportButton label={nextLabel} onClick={onNext} disabled={disabled}>
        <SkipForward className="size-5" fill="currentColor" />
      </TransportButton>
    </div>
  );
}
