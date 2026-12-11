import { ChevronDown } from "lucide-react";
import type { PlaylistMarker } from "@/lib/player/playlist-markers";
import { cn } from "@/lib/utils";

/**
 * Marker row body: a rule, labelled with a collapse toggle for section starts.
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
        <span className="h-px flex-1 bg-border" />
      </div>
    );
  }
  return (
    <div className="flex min-w-0 flex-1 items-center gap-2">
      <button
        type="button"
        className="flex min-w-0 items-center gap-1 rounded-md py-0.5 pr-1.5 text-playing hover:bg-secondary"
        aria-expanded={!collapsed}
        onClick={onToggle}
      >
        <ChevronDown
          className={cn("size-4 shrink-0 transition-transform", collapsed && "-rotate-90")}
        />
        <span className="min-w-0 truncate text-xs font-semibold tracking-widest uppercase">
          {marker.name}
        </span>
        <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{sectionSize}</span>
      </button>
      <span className="h-px flex-1 bg-playing/60" />
    </div>
  );
}

/**
 * Closing marker of a section: a small tick ending the section's accent bar
 * instead of a full row. It stays a list row, so drops above it land at the
 * end of an expanded section; it is removed together with the section start.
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
      className={cn("relative h-2 select-none", hidden && "hidden")}
      title={title}
    >
      <span
        aria-hidden
        className="absolute top-0 left-1.5 h-1.5 w-3 rounded-bl border-b-2 border-l-2 border-playing/50"
      />
    </li>
  );
}
