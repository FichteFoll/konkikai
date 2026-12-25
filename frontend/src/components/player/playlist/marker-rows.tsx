import { ChevronDown } from "lucide-react";
import type { PlaylistMarker } from "@/lib/player/playlist-markers";
import { cn } from "@/lib/utils";

/**
 * Marker row body: a rule, or for section starts a collapse toggle with the name and count.
 * Section ends look like plain separators, since every marker closes a section.
 */
export function MarkerLine({
  marker,
  collapsed,
  sectionSize,
  onToggle,
}: {
  marker: PlaylistMarker;
  collapsed: boolean;
  sectionSize: number;
  onToggle: () => void;
}) {
  if (marker.kind !== "section") {
    return (
      <div className="flex min-w-0 flex-1 items-center">
        <span className="h-0.5 flex-1 bg-border-strong" />
      </div>
    );
  }
  return (
    <div className="flex min-w-0 flex-1 items-center">
      <button
        type="button"
        className="flex min-w-0 items-center gap-2 rounded-md pr-1.5 text-muted-foreground hover:bg-secondary"
        aria-expanded={!collapsed}
        onClick={onToggle}
      >
        <span className="inline-flex size-[30px] shrink-0 items-center justify-center">
          <ChevronDown className={cn("size-4 transition-transform", collapsed && "-rotate-90")} />
        </span>
        <span className="min-w-0 truncate text-sm font-bold text-foreground">{marker.name}</span>
        <span className="shrink-0 text-[13px] text-muted-foreground tabular-nums">
          {sectionSize}
        </span>
      </button>
    </div>
  );
}

/**
 * Closing marker of a section: a row without height or visible content.
 * It stays a list row, so drops above it land at the end of an expanded section;
 * it is removed together with the section start.
 */
export function SectionEndRow({
  index,
  title,
  hidden,
}: {
  index: number;
  title: string;
  /** The section is collapsed. */
  hidden: boolean;
}) {
  return (
    <li
      data-playlist-index={index}
      data-section-end
      className={cn("h-0 select-none", hidden && "hidden")}
      title={title}
    />
  );
}
