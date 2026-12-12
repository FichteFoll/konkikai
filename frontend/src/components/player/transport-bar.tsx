import { useState } from "react";
import { PlayerTransport } from "@/components/player/transport";
import { VolumePopover } from "@/components/player/volume-popover";
import { cn } from "@/lib/utils";
import { getDisplayPosition } from "@/lib/player/player-runtime";
import { posterIndex } from "@/lib/player/poster";
import { usePlayerStore } from "@/lib/player/store";
import type { MediaItem } from "@/lib/player/types";
import { useClock } from "@/lib/player/use-clock";

/** Thumbnail URL, or null while the backend still renders it (same rule as `Cover`). */
function readyThumbnail(url: string | undefined): string | null {
  const trimmed = (url ?? "").trim();
  if (!trimmed || trimmed.includes("/thumb/_pending") || trimmed.includes("_pending.webp")) {
    return null;
  }
  return trimmed;
}

/** Non-interactive playback progress along the bar's top edge. */
function BarProgress() {
  const playback = usePlayerStore((s) => s.playback);
  const now = useClock(playback.status === "Playing", 1000);
  const duration = playback.duration;
  const position = getDisplayPosition({ playback }, now);
  const pct = duration > 0 ? Math.min(100, Math.max(0, (position / duration) * 100)) : 0;

  return (
    <div aria-hidden="true" className="absolute inset-x-0 top-0 h-0.5 bg-foreground/10">
      <div className="h-full bg-playing" style={{ width: `${pct}%` }} />
    </div>
  );
}

/**
 * AniList cover, else the video thumbnail, else letter art.
 * Mounted with a key per URL pair, so the failure count starts over when they change.
 */
function CoverArt({
  item,
  coverUrl,
  thumbnail,
}: {
  item: MediaItem | null;
  coverUrl: string | null;
  thumbnail: string | null;
}) {
  const [failures, setFailures] = useState(0);
  const images = [
    coverUrl ? { src: coverUrl, position: "object-[center_25%]" } : null,
    thumbnail ? { src: thumbnail, position: "object-center" } : null,
  ].filter((image) => image !== null);
  const image = item ? images[failures] : undefined;

  if (image) {
    return (
      <img
        key={image.src}
        src={image.src}
        alt=""
        decoding="async"
        className={cn("size-full object-cover", image.position)}
        onError={() => setFailures((n) => n + 1)}
      />
    );
  }

  const title = item?.title || "?";
  const initial = title.replace(/^the\s+/i, "").charAt(0) || "?";
  return (
    <div
      className={cn(
        `poster poster-${posterIndex(title)}`,
        "flex size-full items-center justify-center",
      )}
    >
      <span className="font-display text-xl leading-none">{initial}</span>
    </div>
  );
}

/** Mini player fixed to the bottom of narrow remote clients; the host UI uses mpv itself. */
export function TransportBar({
  item,
  coverUrl,
  onCoverClick,
}: {
  /** The current playlist item. */
  item: MediaItem | null;
  /** AniList cover image of `item`. */
  coverUrl: string | null;
  onCoverClick?: () => void;
}) {
  const playbackThumbnail = usePlayerStore((s) => s.playback.thumbnail);
  const volume = usePlayerStore((s) => s.playback.volume);
  const muted = usePlayerStore((s) => s.playback.muted);
  const setVolume = usePlayerStore((s) => s.setVolume);
  const toggleMute = usePlayerStore((s) => s.toggleMute);

  const thumbnail = item ? readyThumbnail(playbackThumbnail || item.thumbnail) : null;
  const episodeLabel = item?.episodeLabel;

  return (
    <div
      data-transport-bar
      className="fixed inset-x-0 bottom-0 z-50 h-[var(--transport-bar-h)] border-t border-border bg-background px-3 pt-2 pb-[max(0.5rem,env(safe-area-inset-bottom))]"
      style={{ transform: "translateZ(0)" }}
    >
      <BarProgress />
      <div className="grid h-full grid-cols-[1fr_auto_1fr] items-center gap-2">
        <button
          type="button"
          aria-label="Show now playing"
          className="relative size-14 shrink-0 justify-self-start overflow-hidden rounded-lg bg-subtle shadow-[var(--shadow-border)]"
          onClick={onCoverClick}
        >
          <CoverArt
            key={`${coverUrl ?? ""}|${thumbnail ?? ""}`}
            item={item}
            coverUrl={coverUrl}
            thumbnail={thumbnail}
          />
          {episodeLabel ? (
            <span className="absolute inset-x-0 bottom-0 bg-background/80 text-center font-mono text-[10px] leading-4">
              {episodeLabel}
            </span>
          ) : null}
        </button>
        <PlayerTransport />
        <div className="flex justify-end">
          <VolumePopover
            volume={volume}
            muted={muted}
            onChange={setVolume}
            onToggleMute={toggleMute}
          />
        </div>
      </div>
    </div>
  );
}
