import { useEffect, useRef, useState, useMemo, type CSSProperties } from "react";
import { cn } from "@/lib/utils";
import { posterIndex } from "@/lib/player/poster";
import type { MediaItem } from "@/lib/player/types";

function PlaceholderArt({ item, className }: { item: MediaItem; className?: string }) {
  const { idx, initial } = useMemo(() => {
    const title = item.title || "?";
    return {
      idx: posterIndex(title),
      initial: title.replace(/^the\s+/i, "").charAt(0) || "?",
    };
  }, [item.title]);

  const isAudio = item.kind === "audio";

  return (
    <div
      className={cn(
        `poster poster-${idx}`,
        isAudio ? "mx-auto aspect-square w-full max-w-md" : "aspect-video w-full",
        className,
      )}
    >
      <span className="poster-orb poster-orb-tr" aria-hidden="true" />
      <span className="poster-orb poster-orb-bl" aria-hidden="true" />
      <span className="poster-bar top-1/4 left-0 h-px w-2/3" aria-hidden="true" />
      <div className="relative flex h-full items-end justify-between p-5 sm:p-6">
        <span className="font-display text-7xl leading-none tracking-tight sm:text-8xl">
          {initial}
        </span>
        <span className="text-xs font-medium tracking-widest text-current/70 uppercase">
          {item.year ?? item.kind}
        </span>
      </div>
    </div>
  );
}

/**
 * Shows the video thumbnail extracted by ffmpeg, or the letter placeholder by default.
 * The thumbnail network request (and thus ffmpeg) only starts
 * once the thumbnail is actually visible in the viewport.
 */
export function Thumbnail({
  item,
  thumbnail,
  playing,
  className,
  style,
}: {
  item: MediaItem | null;
  /** Absolute or relative art URL — must be set for a network request. */
  thumbnail?: string | null;
  playing?: boolean;
  className?: string;
  style?: CSSProperties;
}) {
  const rawSrc = (thumbnail || item?.thumbnail || "").trim();
  const candidate =
    !rawSrc || rawSrc.includes("/thumb/_pending") || rawSrc.includes("_pending.webp")
      ? ""
      : rawSrc;
  const [visible, setVisible] = useState(false);
  const [imgOk, setImgOk] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const hasItem = !!item;

  useEffect(() => {
    setVisible(false);
    setImgOk(false);
  }, [candidate]);

  useEffect(() => {
    const el = rootRef.current;
    if (!el || !candidate || !hasItem) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setVisible(true);
          io.disconnect();
        }
      },
      { root: null, rootMargin: "50px", threshold: 0.01 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [candidate, hasItem]);

  if (!item) {
    return (
      <div
        className={cn(
          "relative flex aspect-video items-center justify-center overflow-hidden rounded-xl bg-subtle shadow-[var(--shadow-border)]",
          className,
        )}
        style={style}
      >
        <div className="text-center">
          <p className="text-sm font-medium text-muted-foreground">Nothing is playing</p>
          <p className="mt-1 text-xs text-fg-subtle">Choose a player or a playlist item</p>
        </div>
      </div>
    );
  }

  const isAudio = item.kind === "audio";
  const src = visible ? candidate : "";

  return (
    <div
      ref={rootRef}
      className={cn(
        "relative overflow-hidden rounded-xl shadow-[var(--shadow-border)]",
        playing && "ring-2 ring-playing/70",
        className,
      )}
      style={style}
    >
      <PlaceholderArt item={item} />

      {src ? (
        <img
          key={src}
          src={src}
          alt=""
          decoding="async"
          className={cn(
            "absolute inset-0 h-full w-full object-cover transition-opacity duration-500",
            isAudio && "object-contain bg-black/40",
            imgOk ? "opacity-100" : "opacity-0",
          )}
          onLoad={() => setImgOk(true)}
          onError={() => {
            console.warn("[Thumbnail] thumb error:", src);
          }}
        />
      ) : null}
    </div>
  );
}
