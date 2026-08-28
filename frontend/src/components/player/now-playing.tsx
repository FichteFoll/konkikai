import { Cover } from "@/components/player/cover";
import { SeekBar } from "@/components/player/seek-bar";
import { Transport } from "@/components/player/transport";
import { VolumeControl } from "@/components/player/volume-control";
import type { MediaItem, PlaybackStatus, SkipSeconds } from "@/lib/player/types";

export function NowPlaying({
  track,
  thumbnail,
  status,
  position,
  volume,
  muted,
  skipSeconds,
  showRemaining,
  onPlayPause,
  onPrevious,
  onNext,
  onSkipBack,
  onSkipForward,
  onSeek,
  onVolume,
  onToggleMute,
  onToggleRemaining,
}: {
  track: MediaItem | null;
  /** Live /thumb/… URL — always prefer this over track.thumbnail */
  thumbnail?: string | null;
  status: PlaybackStatus;
  position: number;
  volume: number;
  muted: boolean;
  skipSeconds: SkipSeconds;
  showRemaining: boolean;
  onPlayPause: () => void;
  onPrevious: () => void;
  onNext: () => void;
  onSkipBack: () => void;
  onSkipForward: () => void;
  onSeek: (seconds: number) => void;
  onVolume: (value: number) => void;
  onToggleMute: () => void;
  onToggleRemaining: () => void;
}) {
  const disabled = !track;
  const art = (thumbnail || track?.thumbnail || "").trim() || null;

  // Fallback placeholder item so Cover still mounts when we only have art URL
  const displayTrack: MediaItem = track ?? {
    id: "pending",
    title: "…",
    artist: "",
    duration: 0,
    source: "",
    kind: "video",
  };

  return (
    <div className="flex flex-col gap-5">
      <Cover item={displayTrack} thumbnail={art} playing={status === "Playing"} />

      <div className="min-h-16">
        <p className="text-xs font-medium tracking-[0.16em] text-muted-foreground uppercase">
          {status === "Playing" ? "Playing" : status === "Paused" ? "Paused" : "Stopped"}
        </p>
        <h1 className="font-display mt-1 text-2xl leading-tight tracking-tight sm:text-3xl">
          {track?.title ?? "No media"}
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {track
            ? [track.artist, track.year].filter(Boolean).join(" · ") || " "
            : "Select a player with an active session"}
        </p>
      </div>
      <SeekBar
        position={position}
        duration={track?.duration ?? 0}
        onSeek={onSeek}
        showRemaining={showRemaining}
        onToggleRemaining={onToggleRemaining}
      />
      <Transport
        status={status}
        skipSeconds={skipSeconds}
        disabled={disabled}
        onPlayPause={onPlayPause}
        onPrevious={onPrevious}
        onNext={onNext}
        onSkipBack={onSkipBack}
        onSkipForward={onSkipForward}
      />
      <VolumeControl
        volume={volume}
        muted={muted}
        onChange={onVolume}
        onToggleMute={onToggleMute}
      />
    </div>
  );
}
