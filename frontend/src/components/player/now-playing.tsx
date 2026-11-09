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
      {/* From xl the column is wide enough for the cover to push the controls out of
          its overflow-hidden column on short viewports, so the height caps its width. */}
      <Cover
        item={displayTrack}
        thumbnail={art}
        playing={status === "Playing"}
        className="xl:max-w-[calc((100dvh_-_28rem)*16/9)]"
      />

      <div className="w-full min-h-16 min-w-0">
        <p className="text-xs font-medium tracking-[0.16em] text-muted-foreground uppercase">
          {status === "Playing" ? "Playing" : status === "Paused" ? "Paused" : "Stopped"}
        </p>
        {/*
          Prefer word boundaries; only break inside a token if it alone exceeds the line.
          Avoid break-all (word-break: break-all) — that splits "Gundam" into "Gunda-m".
          overflow-wrap: anywhere also helps flex/grid min-content not expand the column
          for release-style names with no spaces.
        */}
        <h1 className="font-display mt-1 w-full text-2xl leading-tight tracking-tight [overflow-wrap:anywhere] [word-break:normal] sm:text-3xl">
          {track?.title ?? "No media"}
        </h1>
        <p className="mt-1 w-full text-sm text-muted-foreground [overflow-wrap:anywhere] [word-break:normal]">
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
        enabled={!selectedPlayer || selectedPlayer === "mpv" || selectedPlayer.startsWith("mpv")}
        refreshKey={`${track?.source ?? ""}|${track?.title ?? ""}|${status}`}
      />
    </div>
  );
}
