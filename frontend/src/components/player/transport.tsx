import type { ReactNode } from "react";
import {
  Pause,
  Play,
  RotateCcw,
  RotateCw,
  SkipBack,
  SkipForward,
  StepBack,
  StepForward,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { getActiveTrack } from "@/lib/player/player-runtime";
import { usePlayerStore } from "@/lib/player/store";
import type { PlaybackStatus } from "@/lib/player/types";

/** Sizes of the buttons in `PlaybackControls`, which scale with the row's width. */
const FLUID_SIZE = "size-[clamp(2.25rem,12cqi,3rem)]";
const FLUID_LARGE_SIZE = "size-[clamp(3rem,16cqi,4rem)]";

function TransportButton({
  label,
  onClick,
  children,
  large,
  primary,
  disabled,
  sizeClassName,
}: {
  label: string;
  onClick: () => void;
  children: ReactNode;
  large?: boolean;
  primary?: boolean;
  disabled?: boolean;
  /** Replaces the fixed size given by `large`. */
  sizeClassName?: string;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      className={cn(
        "inline-flex shrink-0 items-center justify-center rounded-full transition-[background-color,transform,opacity] duration-150 ease-out active:not-disabled:scale-[0.96] disabled:opacity-35",
        sizeClassName ?? (large ? "size-16" : "size-12"),
        primary
          ? "bg-primary text-primary-foreground"
          : "bg-secondary text-foreground hover:bg-secondary/80",
      )}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

function SkipIcon({ forward, seconds }: { forward?: boolean; seconds: number }) {
  const Icon = forward ? RotateCw : RotateCcw;
  return (
    <span className="relative inline-flex items-center justify-center">
      <Icon className="size-5" />
      <span className="skip-label">{seconds}</span>
    </span>
  );
}

function PlayPauseIcon({ playing }: { playing: boolean }) {
  return (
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
  );
}

export function Transport({
  status,
  skipSeconds,
  disabled,
  onPlayPause,
  onSkipBack,
  onSkipForward,
}: {
  status: PlaybackStatus;
  skipSeconds: number;
  disabled?: boolean;
  onPlayPause: () => void;
  onSkipBack: () => void;
  onSkipForward: () => void;
}) {
  const playing = status === "Playing";

  return (
    <div className="flex items-center justify-center gap-2 sm:gap-3">
      <TransportButton
        label={`Skip back ${skipSeconds} seconds`}
        onClick={onSkipBack}
        disabled={disabled}
      >
        <SkipIcon seconds={skipSeconds} />
      </TransportButton>
      <TransportButton
        label={playing ? "Pause" : "Play"}
        onClick={onPlayPause}
        disabled={disabled}
        large
        primary
      >
        <PlayPauseIcon playing={playing} />
      </TransportButton>
      <TransportButton
        label={`Skip forward ${skipSeconds} seconds`}
        onClick={onSkipForward}
        disabled={disabled}
      >
        <SkipIcon forward seconds={skipSeconds} />
      </TransportButton>
    </div>
  );
}

function useHasActiveTrack(): boolean {
  return usePlayerStore(
    (s) =>
      getActiveTrack({
        playlist: s.playlist,
        currentIndex: s.currentIndex,
        playback: s.playback,
      }) !== null,
  );
}

/** Play/pause and skip state and actions from the player store. */
function useTransportState() {
  const status = usePlayerStore((s) => s.playback.status);
  const hasTrack = useHasActiveTrack();
  const skipSeconds = usePlayerStore((s) => s.skipSeconds);
  const playPause = usePlayerStore((s) => s.playPause);
  const seekRelative = usePlayerStore((s) => s.seekRelative);
  return {
    status,
    hasTrack,
    skipSeconds,
    playPause,
    skipBack: () => seekRelative(-skipSeconds),
    skipForward: () => seekRelative(skipSeconds),
  };
}

/** `Transport` wired to the player store. */
export function PlayerTransport() {
  const { status, hasTrack, skipSeconds, playPause, skipBack, skipForward } = useTransportState();

  return (
    <Transport
      status={status}
      skipSeconds={skipSeconds}
      disabled={!hasTrack}
      onPlayPause={playPause}
      onSkipBack={skipBack}
      onSkipForward={skipForward}
    />
  );
}

/**
 * All playback buttons in one row, wired to the store:
 * previous playlist item and chapter, skip back, play/pause, skip forward,
 * next chapter and playlist item.
 * The row is a size container, so the buttons shrink to fit narrow columns.
 */
export function PlaybackControls() {
  const { status, hasTrack, skipSeconds, playPause, skipBack, skipForward } = useTransportState();
  const chapters = usePlayerStore((s) => s.chapters);
  const chapterIndex = usePlayerStore((s) => s.chapterIndex);
  const playlistPrevious = usePlayerStore((s) => s.playlistPrevious);
  const playlistNext = usePlayerStore((s) => s.playlistNext);
  const chapterPrevious = usePlayerStore((s) => s.chapterPrevious);
  const chapterNext = usePlayerStore((s) => s.chapterNext);

  const playing = status === "Playing";
  const noPreviousChapter = chapters.length === 0 || (chapterIndex != null && chapterIndex <= 0);
  const noNextChapter =
    chapters.length === 0 || (chapterIndex != null && chapterIndex >= chapters.length - 1);

  return (
    <div className="@container w-full">
      <div className="mx-auto flex max-w-md items-center justify-between">
        <TransportButton
          label="Previous playlist item"
          onClick={playlistPrevious}
          disabled={!hasTrack}
          sizeClassName={FLUID_SIZE}
        >
          <SkipBack className="size-5" fill="currentColor" />
        </TransportButton>
        <TransportButton
          label="Previous chapter"
          onClick={chapterPrevious}
          disabled={noPreviousChapter}
          sizeClassName={FLUID_SIZE}
        >
          <StepBack className="size-5" />
        </TransportButton>
        <TransportButton
          label={`Skip back ${skipSeconds} seconds`}
          onClick={skipBack}
          disabled={!hasTrack}
          sizeClassName={FLUID_SIZE}
        >
          <SkipIcon seconds={skipSeconds} />
        </TransportButton>
        <TransportButton
          label={playing ? "Pause" : "Play"}
          onClick={playPause}
          disabled={!hasTrack}
          primary
          sizeClassName={FLUID_LARGE_SIZE}
        >
          <PlayPauseIcon playing={playing} />
        </TransportButton>
        <TransportButton
          label={`Skip forward ${skipSeconds} seconds`}
          onClick={skipForward}
          disabled={!hasTrack}
          sizeClassName={FLUID_SIZE}
        >
          <SkipIcon forward seconds={skipSeconds} />
        </TransportButton>
        <TransportButton
          label="Next chapter"
          onClick={chapterNext}
          disabled={noNextChapter}
          sizeClassName={FLUID_SIZE}
        >
          <StepForward className="size-5" />
        </TransportButton>
        <TransportButton
          label="Next playlist item"
          onClick={playlistNext}
          disabled={!hasTrack}
          sizeClassName={FLUID_SIZE}
        >
          <SkipForward className="size-5" fill="currentColor" />
        </TransportButton>
      </div>
    </div>
  );
}
