import { useMemo, type ReactNode } from "react";
import { Thumbnail } from "@/components/player/thumbnail";
import { SeekBar } from "@/components/player/seek-bar";
import { PlaybackControls } from "@/components/player/transport";
import { VolumeControl } from "@/components/player/volume-control";
import { konkikaiApi } from "@/lib/player/api";
import { getActiveTrack } from "@/lib/player/player-runtime";
import { usePlayerStore } from "@/lib/player/store";
import { cn } from "@/lib/utils";
import type { MediaItem } from "@/lib/player/types";

export function NowPlaying({
  layout,
  infoPanel,
  className,
  onMenuSlot,
  showRemaining,
  onSeek,
  onVolume,
  onToggleMute,
  onToggleRemaining,
}: {
  /**
   * `sheet` puts the info panel between the title and the controls, so that the controls
   * stay at the bottom within thumb reach; `column` puts it below the controls.
   */
  layout: "sheet" | "column";
  /** Rendered as a direct child of the root, so that its own `flex-1` takes the free height. */
  infoPanel: ReactNode;
  /**
   * Classes for the root column. Give it a fixed height, e.g. `min-h-0 flex-1`,
   * so that the info panel scrolls instead of growing it.
   */
  className?: string;
  /** Receives the element the current item's menu is portaled into. */
  onMenuSlot?: (el: HTMLElement | null) => void;
  showRemaining: boolean;
  onSeek: (seconds: number) => void;
  onVolume: (value: number) => void;
  onToggleMute: () => void;
  onToggleRemaining: () => void;
}) {
  const playback = usePlayerStore((s) => s.playback);
  const playlist = usePlayerStore((s) => s.playlist);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const track = useMemo(
    () => getActiveTrack({ playlist, currentIndex, playback }),
    [playlist, currentIndex, playback],
  );
  const { status, volume, muted } = playback;
  const thumbnail = playback.thumbnail || konkikaiApi.pendingThumb();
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
    <div className={cn("flex min-w-0 max-w-full flex-col gap-5", className)}>
      {/* From xl the column is wide enough for the thumbnail to push the controls below the
          fold on short viewports, so the height caps its width. 28rem is the height of
          everything else in the column with a one-line title. */}
      <Thumbnail
        item={displayTrack}
        thumbnail={art}
        playing={status === "Playing"}
        className="xl:max-w-[calc((100dvh_-_28rem)*16/9)]"
      />

      <div className="flex w-full min-w-0 items-start gap-2">
        <div className="min-h-14 min-w-0 flex-1">
          {/*
            Prefer word boundaries; only break inside a token if it alone exceeds the line.
            Avoid break-all (word-break: break-all) — that splits "Gundam" into "Gunda-m".
            overflow-wrap: anywhere also helps flex/grid min-content not expand the column
            for release-style names with no spaces.
          */}
          <h1 className="font-display w-full text-xl leading-tight tracking-tight [overflow-wrap:anywhere] [word-break:normal] sm:text-2xl">
            {track?.title ?? "No media"}
          </h1>
          <p className="mt-1 w-full text-sm text-muted-foreground [overflow-wrap:anywhere] [word-break:normal]">
            {track
              ? [track.artist, track.year].filter(Boolean).join(" · ") || " "
              : "Nothing in the playlist"}
          </p>
        </div>
        {onMenuSlot ? <div ref={onMenuSlot} className="shrink-0" /> : null}
      </div>
      {layout === "sheet" ? infoPanel : null}
      <div className={cn("flex flex-col gap-5", layout === "sheet" && "mt-auto")}>
        <SeekBar
          onSeek={onSeek}
          showRemaining={showRemaining}
          onToggleRemaining={onToggleRemaining}
        />
        <PlaybackControls />
        <VolumeControl
          volume={volume}
          muted={muted}
          onChange={onVolume}
          onToggleMute={onToggleMute}
        />
      </div>
      {layout === "column" ? infoPanel : null}
    </div>
  );
}
