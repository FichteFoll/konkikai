import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Thumbnail } from "@/components/player/thumbnail";
import { SeekBar } from "@/components/player/seek-bar";
import { PlaybackControls } from "@/components/player/transport";
import { VolumeControl } from "@/components/player/volume-control";
import type { AnilistRowInfo } from "@/components/player/playlist/use-anilist-row-info";
import { displayTitle } from "@/lib/player/anilist-title-language";
import { ANILIST_TONE_CLASS, anilistEpisodeTone } from "@/lib/player/anilist-tones";
import { konkikaiApi } from "@/lib/player/api";
import { fitNowPlaying, type FitInput } from "@/lib/player/now-playing-fit";
import { nowPlayingDetail, nowPlayingHeading } from "@/lib/player/now-playing-lines";
import { getActiveTrack } from "@/lib/player/player-runtime";
import { usePlayerStore } from "@/lib/player/store";
import { cn } from "@/lib/utils";
import type { MediaItem } from "@/lib/player/types";

/** The audio placeholder's `max-w-md` in `Thumbnail`. */
const AUDIO_THUMBNAIL_MAX_PX = 448;

type ColumnMeasure = Pick<FitInput, "columnHeight" | "columnWidth" | "fixedHeight" | "gap">;

function sameMeasure(a: ColumnMeasure, b: ColumnMeasure): boolean {
  return (
    a.columnHeight === b.columnHeight &&
    a.columnWidth === b.columnWidth &&
    a.fixedHeight === b.fixedHeight &&
    a.gap === b.gap
  );
}

/**
 * Measures the root and its two fixed blocks for `fitNowPlaying`; null before the first
 * measurement. Only the wide layout applies the fit; there, the root's height comes from
 * its parent, and the fit only changes the thumbnail and whether the panel is rendered,
 * neither of which affects these sizes. The narrow page grows with its content instead.
 */
function useColumnMeasure() {
  const rootRef = useRef<HTMLDivElement>(null);
  const titleRef = useRef<HTMLDivElement>(null);
  const controlsRef = useRef<HTMLDivElement>(null);
  const [measure, setMeasure] = useState<ColumnMeasure | null>(null);

  useEffect(() => {
    const root = rootRef.current;
    const title = titleRef.current;
    const controls = controlsRef.current;
    if (!root || !title || !controls) return;
    const update = () => {
      // The root has no padding, so its client box is its content box.
      const next: ColumnMeasure = {
        columnHeight: root.clientHeight,
        columnWidth: root.clientWidth,
        fixedHeight: title.getBoundingClientRect().height + controls.getBoundingClientRect().height,
        gap: parseFloat(getComputedStyle(root).rowGap) || 0,
      };
      setMeasure((prev) => (prev && sameMeasure(prev, next) ? prev : next));
    };
    const observer = new ResizeObserver(update);
    for (const el of [root, title, controls]) observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return { rootRef, titleRef, controlsRef, measure };
}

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
  volumeAccessory,
  anilistInfo,
  anilistLoggedIn,
}: {
  /**
   * `narrow` (the page of narrow remotes) scrolls with the document as a whole:
   * everything is shown at its natural size, the info panel sits between the title and
   * the controls, and the controls are pinned to the bottom of the viewport within thumb
   * reach. `wide` (the left column) fits a fixed height by shrinking or hiding the
   * thumbnail and the panel, and puts the panel below the controls.
   */
  layout: "narrow" | "wide";
  /**
   * Rendered as a direct child of the root. In the wide column, its own `flex-1` takes the
   * free height; on the narrow page, its content grows the page.
   */
  infoPanel: ReactNode;
  /**
   * Classes for the root column. In the wide column, give it a fixed height, e.g.
   * `min-h-0 flex-1`, so that the info panel scrolls instead of growing it; on the narrow
   * page, let it grow (e.g. `flex-1`), so that the controls sit at the viewport bottom
   * when the content is short.
   */
  className?: string;
  /** Receives the element the current item's menu is portaled into. */
  onMenuSlot?: (el: HTMLElement | null) => void;
  showRemaining: boolean;
  onSeek: (seconds: number) => void;
  onVolume: (value: number) => void;
  onToggleMute: () => void;
  onToggleRemaining: () => void;
  /** Shown at the right end of the volume row, taking width from the slider. */
  volumeAccessory?: ReactNode;
  /** AniList info by source, for the series title and the episode number's colour. */
  anilistInfo: Record<string, AnilistRowInfo>;
  anilistLoggedIn: boolean;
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

  const titleLanguage = usePlayerStore((s) => s.anilistTitleLanguage);
  const info = track ? anilistInfo[track.source] : undefined;
  const heading = track ? nowPlayingHeading(track, playlist[currentIndex]) : null;
  const title = heading ? displayTitle(heading.title, info?.names, titleLanguage) : "No media";
  const episodeTone =
    anilistLoggedIn && info?.inList && info.effectiveEpisode != null
      ? anilistEpisodeTone(info.effectiveEpisode, info.progress ?? null, {
          aboveCurrent: false,
          isCurrent: true,
        })
      : null;
  const itemId = track?.id ?? null;
  const [titleExpanded, setTitleExpanded] = useState(false);
  const [titleItemId, setTitleItemId] = useState(itemId);
  // Every item change starts collapsed, even when the next item has the same title.
  if (titleItemId !== itemId) {
    setTitleItemId(itemId);
    setTitleExpanded(false);
  }

  const { rootRef, titleRef, controlsRef, measure } = useColumnMeasure();
  const isAudio = displayTrack.kind === "audio";
  const aspect = isAudio ? 1 : 16 / 9;
  // Before the first measurement, and always on the narrow page, which scrolls as a whole,
  // everything is rendered at its natural size.
  const fit =
    measure && layout === "wide"
      ? fitNowPlaying({
          ...measure,
          fixedCount: 2,
          thumbnailAspect: aspect,
          thumbnailMaxWidth: isAudio ? AUDIO_THUMBNAIL_MAX_PX : measure.columnWidth,
        })
      : null;
  const thumbnailHeight = fit ? fit.thumbnailHeight : undefined;
  const panel = !fit || fit.showPanel ? infoPanel : null;
  const volumeControl = (
    <VolumeControl volume={volume} muted={muted} onChange={onVolume} onToggleMute={onToggleMute} />
  );

  return (
    <div ref={rootRef} className={cn("flex min-w-0 max-w-full flex-col gap-5", className)}>
      {thumbnailHeight === null ? null : (
        <Thumbnail
          item={displayTrack}
          thumbnail={art}
          playing={status === "Playing"}
          className={thumbnailHeight === undefined ? undefined : "mx-auto max-w-full shrink-0"}
          style={
            thumbnailHeight === undefined
              ? undefined
              : { width: Math.floor(thumbnailHeight * aspect) }
          }
        />
      )}

      <div ref={titleRef} className="flex w-full min-w-0 items-start gap-2">
        <div className="min-h-14 min-w-0 flex-1">
          {/*
            Prefer word boundaries; only break inside a token if it alone exceeds the line.
            Avoid break-all (word-break: break-all) — that splits "Gundam" into "Gunda-m".
            overflow-wrap: anywhere also helps flex/grid min-content not expand the column
            for release-style names with no spaces.
          */}
          <h1 className="w-full text-xl font-black leading-tight tracking-tight [overflow-wrap:anywhere] [word-break:normal] sm:text-2xl">
            <button
              type="button"
              aria-expanded={titleExpanded}
              title={track ? title : undefined}
              className="block w-full cursor-pointer text-left"
              onClick={() => setTitleExpanded((expanded) => !expanded)}
            >
              {/* The clamp sits on a block inside the button, since line-clamp is unreliable
                  on the button's own anonymous content box. */}
              <span className={cn("block", !titleExpanded && "line-clamp-3")}>
                {title}
                {heading?.episodeLabel ? (
                  <span
                    className={cn(
                      "ml-2 whitespace-nowrap font-mono text-base font-semibold tracking-normal sm:text-lg",
                      episodeTone ? ANILIST_TONE_CLASS[episodeTone] : "text-muted-foreground",
                    )}
                  >
                    {heading.episodeLabel}
                  </span>
                ) : null}
              </span>
            </button>
          </h1>
          <p className="mt-1 w-full text-sm text-muted-foreground [overflow-wrap:anywhere] [word-break:normal]">
            {track ? nowPlayingDetail(track) || " " : "Nothing in the playlist"}
          </p>
        </div>
        {onMenuSlot ? <div ref={onMenuSlot} className="shrink-0" /> : null}
      </div>
      {layout === "narrow" ? panel : null}
      <div
        ref={controlsRef}
        className={cn(
          "flex flex-col gap-5",
          // Pinned while the page scrolls underneath; -mx-4 spans the page padding.
          layout === "narrow" &&
            "sticky bottom-0 z-10 -mx-4 mt-auto border-t border-border bg-background px-4 pt-3 pb-[max(0.5rem,env(safe-area-inset-bottom))]",
        )}
      >
        <SeekBar
          onSeek={onSeek}
          showRemaining={showRemaining}
          onToggleRemaining={onToggleRemaining}
        />
        {layout === "narrow" ? (
          // Lifts the row so that the seek times sit beside the top of the play button,
          // above the smaller outer buttons: those are centred in the row, so they start
          // (play - outer) / 2, about 10 px, below its top, and the gap above is 20 px.
          // 24 px leaves them about 6 px below the times.
          <div className="-mt-6">
            <PlaybackControls large />
          </div>
        ) : (
          <PlaybackControls />
        )}
        {volumeAccessory ? (
          <div className="flex items-center gap-2">
            <div className="min-w-0 flex-1">{volumeControl}</div>
            {volumeAccessory}
          </div>
        ) : (
          volumeControl
        )}
      </div>
      {layout === "wide" ? panel : null}
    </div>
  );
}
