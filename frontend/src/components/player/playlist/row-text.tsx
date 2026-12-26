import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { rowTextLayout, type RowTextLayout } from "@/lib/player/playlist-row-style";
import { cn } from "@/lib/utils";

/** The `gap-1.5` between title, episode and badges. */
const GAP_PX = 6;

let measureContext: CanvasRenderingContext2D | null = null;

/** The one-line width of an element's text, whether or not it is wrapped or cut off right now. */
function naturalTextWidth(el: HTMLElement): number {
  measureContext ??= document.createElement("canvas").getContext("2d");
  if (!measureContext) return el.scrollWidth;
  measureContext.font = getComputedStyle(el).font;
  return Math.ceil(measureContext.measureText(el.textContent ?? "").width);
}

/** Measures which layout fits, after every render, resize and font load. */
function useRowTextLayout() {
  const rootRef = useRef<HTMLDivElement>(null);
  const titleRef = useRef<HTMLSpanElement>(null);
  const episodeRef = useRef<HTMLSpanElement>(null);
  const badgesRef = useRef<HTMLSpanElement>(null);
  const [layout, setLayout] = useState<RowTextLayout>("inline");

  const measure = useCallback(() => {
    const root = rootRef.current;
    const title = titleRef.current;
    if (!root || !title) return;
    const available = root.clientWidth - parseFloat(getComputedStyle(root).paddingRight);
    // Rows hidden by the filter or a collapsed section have no width.
    if (available <= 0) return;
    setLayout(
      rowTextLayout({
        available,
        title: naturalTextWidth(title),
        episode: episodeRef.current?.offsetWidth ?? 0,
        badges: badgesRef.current?.offsetWidth ?? 0,
        gap: GAP_PX,
      }),
    );
  }, []);

  // No dependencies: title, colours (font weight) and badges all change the widths.
  useLayoutEffect(measure);

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const observer = new ResizeObserver(measure);
    observer.observe(root);
    document.fonts.addEventListener("loadingdone", measure);
    return () => {
      observer.disconnect();
      document.fonts.removeEventListener("loadingdone", measure);
    };
  }, [measure]);

  return { layout, rootRef, titleRef, episodeRef, badgesRef };
}

/**
 * The text of a playlist row, at most two lines so that all rows keep the same height.
 * Everything stays on one line while it fits (see `RowTextLayout`);
 * a wrapped title replaces the subtitle, which then moves into the tooltip.
 */
export function RowText({
  className,
  title,
  titleClassName,
  titleTooltip,
  episode,
  badges,
  subtitle,
  subtitleTooltip,
}: {
  className?: string;
  title: string;
  titleClassName?: string;
  titleTooltip: string;
  episode: ReactNode;
  badges: ReactNode;
  subtitle: string;
  subtitleTooltip: string;
}) {
  const { layout, rootRef, titleRef, episodeRef, badgesRef } = useRowTextLayout();

  const episodeSlot = episode ? (
    <span ref={episodeRef} className="shrink-0">
      {episode}
    </span>
  ) : null;
  const badgeSlot = badges ? (
    <span
      ref={badgesRef}
      className={cn(
        "flex items-center gap-1.5 self-center",
        layout === "wrapped" ? "min-w-0 overflow-hidden" : "max-w-full shrink-0",
      )}
    >
      {badges}
    </span>
  ) : null;

  if (layout === "wrapped") {
    return (
      <div ref={rootRef} className={cn("min-w-0 text-left", className)}>
        <div
          // Two lines high even when the title fills only one: the badges sit on the second.
          className="line-clamp-2 min-h-9 text-[15px] leading-[18px] wrap-anywhere"
          title={[titleTooltip, subtitle].filter(Boolean).join("\n")}
        >
          {/* One line high even without an episode, to push the badges to the second line. */}
          <span className={cn("float-right flex h-[18px] items-center", episodeSlot && "ml-1.5")}>
            {episodeSlot}
          </span>
          {badgeSlot ? (
            <span className="float-right clear-right ml-1.5 flex h-[18px] max-w-[65%] items-center">
              {badgeSlot}
            </span>
          ) : null}
          <span ref={titleRef} className={titleClassName}>
            {title}
          </span>
        </div>
      </div>
    );
  }

  const badgesBelow = layout === "badges-below" ? badgeSlot : null;
  return (
    <div ref={rootRef} className={cn("min-w-0 text-left", className)}>
      <div className="flex min-w-0 items-baseline gap-1.5 overflow-hidden">
        <span
          ref={titleRef}
          className={cn("min-w-0 truncate text-[15px] leading-tight", titleClassName)}
          title={titleTooltip}
        >
          {title}
        </span>
        {episodeSlot}
        {badgesBelow ? null : badgeSlot}
      </div>
      {badgesBelow || subtitle ? (
        <div className="flex min-w-0 items-center gap-1.5">
          {badgesBelow}
          {subtitle ? (
            <p
              className="min-w-0 truncate text-xs leading-4 text-muted-foreground"
              title={subtitleTooltip}
            >
              {subtitle}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
