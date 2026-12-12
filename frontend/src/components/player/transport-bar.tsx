import { useRef, useState, type PointerEvent } from "react";
import { PlayerTransport } from "@/components/player/transport";
import { VolumePopover } from "@/components/player/volume-popover";
import { cn } from "@/lib/utils";
import { getDisplayPosition } from "@/lib/player/player-runtime";
import { posterIndex } from "@/lib/player/poster";
import { usePlayerStore } from "@/lib/player/store";
import type { MediaItem } from "@/lib/player/types";
import { useClock } from "@/lib/player/use-clock";
import { SWIPE_MIN_PX, verticalSwipe } from "@/lib/player/vertical-swipe";

/** Thumbnail URL, or null while the backend still renders it (same rule as `Thumbnail`). */
function readyThumbnail(url: string | undefined): string | null {
  const trimmed = (url ?? "").trim();
  if (!trimmed || trimmed.includes("/thumb/_pending") || trimmed.includes("_pending.webp")) {
    return null;
  }
  return trimmed;
}

/** Whether a pointer gesture stayed within tap distance in both directions. */
function isTap(dx: number, dy: number) {
  return Math.abs(dx) < SWIPE_MIN_PX && Math.abs(dy) < SWIPE_MIN_PX;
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
 * AniList key visual, else the video thumbnail, else letter art.
 * Mounted with a key per URL pair, so the failure count starts over when they change.
 */
function ArtImage({
  item,
  keyVisualUrl,
  thumbnail,
}: {
  item: MediaItem | null;
  keyVisualUrl: string | null;
  thumbnail: string | null;
}) {
  const [failures, setFailures] = useState(0);
  const images = [
    keyVisualUrl ? { src: keyVisualUrl, position: "object-[center_25%]" } : null,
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
  keyVisualUrl,
  expanded,
  onExpand,
  onSwipeUp,
  onPull,
}: {
  /** The current playlist item. */
  item: MediaItem | null;
  /** AniList key visual image of `item`. */
  keyVisualUrl: string | null;
  /** Whether the now-playing view that the art opens is shown. */
  expanded: boolean;
  /** Called on a tap on the art or on the bar outside its other buttons. */
  onExpand?: () => void;
  onSwipeUp?: () => void;
  /** Distance in px an upward drag on the bar has covered so far, and null when it ends. */
  onPull?: (distance: number | null) => void;
}) {
  const playbackThumbnail = usePlayerStore((s) => s.playback.thumbnail);
  const volume = usePlayerStore((s) => s.playback.volume);
  const muted = usePlayerStore((s) => s.playback.muted);
  const setVolume = usePlayerStore((s) => s.setVolume);
  const toggleMute = usePlayerStore((s) => s.toggleMute);

  const thumbnail = item ? readyThumbnail(playbackThumbnail || item.thumbnail) : null;
  const episodeLabel = item?.episodeLabel;

  const artRef = useRef<HTMLButtonElement>(null);
  const gesture = useRef<{ x: number; y: number; time: number; onArt: boolean } | null>(null);
  const suppressArtClick = useRef(false);

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    suppressArtClick.current = false;
    const target = e.target as Element;
    // Content portaled out of the bar, such as the volume popover, handles its own gestures.
    if (!e.isPrimary || !e.currentTarget.contains(target)) return;
    const button = target.closest("button");
    if (button && button !== artRef.current) return;
    // Capturing on the art itself keeps it the target of the click that follows a tap.
    (button ?? e.currentTarget).setPointerCapture(e.pointerId);
    gesture.current = { x: e.clientX, y: e.clientY, time: e.timeStamp, onArt: button != null };
  };

  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const start = gesture.current;
    if (!start) return;
    const up = start.y - e.clientY;
    if (up >= SWIPE_MIN_PX && up > Math.abs(e.clientX - start.x)) onPull?.(up);
  };

  const onPointerUp = (e: PointerEvent<HTMLDivElement>) => {
    const start = gesture.current;
    gesture.current = null;
    if (!start) return;
    onPull?.(null);
    const dx = e.clientX - start.x;
    const dy = e.clientY - start.y;
    const swipe = verticalSwipe(dx, dy, e.timeStamp - start.time);
    if (swipe !== null && start.onArt) suppressArtClick.current = true;
    if (swipe === "up") onSwipeUp?.();
    // A tap on the art reaches it as a click, which also works from the keyboard.
    if (!start.onArt && isTap(dx, dy)) onExpand?.();
  };

  const onPointerCancel = () => {
    gesture.current = null;
    onPull?.(null);
  };

  const onArtButtonClick = () => {
    if (suppressArtClick.current) {
      suppressArtClick.current = false;
      return;
    }
    onExpand?.();
  };

  return (
    <div
      data-transport-bar
      className="fixed inset-x-0 bottom-0 z-50 h-[var(--transport-bar-h)] touch-none border-t border-border bg-background px-3 pt-2 pb-[max(0.5rem,env(safe-area-inset-bottom))]"
      // The open now-playing sheet covers it. Still painted, it shows behind the sheet
      // while that is dragged down, and still bounds the playlist's visible area.
      inert={expanded}
      style={{ transform: "translateZ(0)" }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerCancel}
    >
      <BarProgress />
      <div className="grid h-full grid-cols-[1fr_auto_1fr] items-center gap-2">
        <button
          ref={artRef}
          type="button"
          aria-label="Show now playing"
          aria-expanded={expanded}
          className="relative size-14 shrink-0 justify-self-start overflow-hidden rounded-lg bg-subtle shadow-[var(--shadow-border)]"
          onClick={onArtButtonClick}
        >
          <ArtImage
            key={`${keyVisualUrl ?? ""}|${thumbnail ?? ""}`}
            item={item}
            keyVisualUrl={keyVisualUrl}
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
