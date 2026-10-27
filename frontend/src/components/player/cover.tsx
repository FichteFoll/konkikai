import { useEffect, useState } from "react";
import { cn } from "@/lib/utils";
import type { MediaItem } from "@/lib/player/types";
import { useMemo } from "react";

function posterIndex(title: string) {
  let hash = 2166136261;
  for (let i = 0; i < title.length; i += 1) {
    hash ^= title.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return Math.abs(hash) % 8;
}


function PlaceholderArt({
  item,
  className,
}: {
  item: MediaItem;
  className?: string;
}) {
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
 * ALWAYS mounts an <img> when `src` is non-empty so the browser issues a
 * /thumb/ request. Letter art sits underneath until onLoad.
 */
export function Cover({
  item,
  thumbnail,
  playing,
  className,
}: {
  item: MediaItem | null;
  /** Absolute or relative art URL — must be set for a network request. */
  thumbnail?: string | null;
  playing?: boolean;
  className?: string;
}) {
  const rawSrc = (thumbnail || item?.thumbnail || "").trim();
  const src =
    !rawSrc || rawSrc.includes("/thumb/_pending") || rawSrc.includes("_pending.webp")
      ? ""
      : rawSrc;
  const [imgOk, setImgOk] = useState(false);

  useEffect(() => {
    setImgOk(false);
  }, [src]);

  if (!item) {
    return (
      <div
        className={cn(
          "relative flex aspect-video items-center justify-center overflow-hidden rounded-xl bg-subtle shadow-[var(--shadow-border)]",
          className,
        )}
      >
        <div className="text-center">
          <p className="text-sm font-medium text-muted-foreground">Nothing is playing</p>
          <p className="mt-1 text-xs text-fg-subtle">Choose a player or a playlist item</p>
        </div>
      </div>
    );
  }

  const isAudio = item.kind === "audio";

  return (
    <div
      className={cn(
        "relative overflow-hidden rounded-xl shadow-[var(--shadow-border)]",
        playing && "ring-2 ring-playing/70",
        className,
      )}
    >
      <PlaceholderArt item={item} />

      {/* Unconditional when src is set — do not gate on load state */}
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
            // Keep the node in the DOM so the failed request stays visible in Network
            console.warn("[Cover] thumb error:", src);
          }}
        />
      ) : null}
    </div>
  );
}
