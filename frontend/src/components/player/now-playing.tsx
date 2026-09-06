import { Cover } from "@/components/player/cover";
import { SeekBar } from "@/components/player/seek-bar";
import { TrackSelects } from "@/components/player/track-selects";
import { VolumeControl } from "@/components/player/volume-control";
import type { MediaItem, PlaybackStatus } from "@/lib/player/types";

export function NowPlaying({
  track,
  thumbnail,
  status,
  volume,
  muted,
  showRemaining,
  selectedPlayer,
  onSeek,
  onVolume,
  onToggleMute,
  onToggleRemaining,
}: {
  track: MediaItem | null;
  thumbnail?: string | null;
  status: PlaybackStatus;
  volume: number;
  muted: boolean;
  showRemaining: boolean;
  /** Used to decide whether mpv track IPC is relevant. */
  selectedPlayer?: string;
  onSeek: (seconds: number) => void;
  onVolume: (value: number) => void;
  onToggleMute: () => void;
  onToggleRemaining: () => void;
}) {
  const art = (thumbnail || track?.thumbnail || "").trim() || null;

  const displayTrack: MediaItem = track ?? {
    id: "pending",
    title: "…",
    artist: "",
    duration: 0,
    source: "",
    kind: "video",
  };

  return (
    <div className="flex min-w-0 max-w-full flex-col gap-5">
      <Cover item={displayTrack} thumbnail={art} playing={status === "Playing"} />

      <div className="min-h-16 min-w-0 max-w-full">
        <p className="text-xs font-medium tracking-[0.16em] text-muted-foreground uppercase">
          {status === "Playing" ? "Playing" : status === "Paused" ? "Paused" : "Stopped"}
        </p>
        {/* break-all: release-style names have no spaces and must not widen the layout */}
        <h1 className="font-display mt-1 max-w-full break-all text-2xl leading-tight tracking-tight sm:text-3xl">
          {track?.title ?? "No media"}
        </h1>
        <p className="mt-1 max-w-full break-all text-sm text-muted-foreground">
          {track
            ? [track.artist, track.year].filter(Boolean).join(" · ") || " "
            : "Select a player with an active session"}
        </p>
      </div>
      <SeekBar
        onSeek={onSeek}
        showRemaining={showRemaining}
        onToggleRemaining={onToggleRemaining}
      />
      <VolumeControl
        volume={volume}
        muted={muted}
        onChange={onVolume}
        onToggleMute={onToggleMute}
      />
      <TrackSelects
        enabled={
          !selectedPlayer ||
          selectedPlayer === "mpv" ||
          selectedPlayer.startsWith("mpv")
        }
        refreshKey={`${track?.source ?? ""}|${track?.title ?? ""}|${status}`}
      />
    </div>
  );
}
