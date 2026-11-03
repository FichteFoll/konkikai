import { ChevronRight, Home } from "lucide-react";
import { rootLabel } from "@/components/player/add-sheet/use-media-browser";
import { cn } from "@/lib/utils";

/** Tabs for the media roots and FTP, and the breadcrumbs of the open folder. */
export function BrowseBar({
  roots,
  rootIndex,
  ftpTab,
  segments,
  onSelectRoot,
  onSelectFtp,
  onHome,
  onCrumb,
}: {
  roots: string[];
  rootIndex: number;
  ftpTab: boolean;
  segments: string[];
  onSelectRoot: (index: number) => void;
  onSelectFtp: () => void;
  onHome: () => void;
  onCrumb: (index: number) => void;
}) {
  return (
    <>
      <div className="flex shrink-0 items-center gap-2 overflow-x-auto px-3 py-2">
        <p className="shrink-0 text-[10px] font-medium tracking-widest text-muted-foreground uppercase">
          Browse
        </p>
        {roots.map((r, i) => (
          <button
            key={r + i}
            type="button"
            onClick={() => onSelectRoot(i)}
            className={cn(
              "shrink-0 rounded-full px-2.5 py-1 text-xs",
              !ftpTab && i === rootIndex ? "bg-secondary font-medium" : "text-muted-foreground",
            )}
            title={r}
          >
            {rootLabel(r)}
          </button>
        ))}
        <button
          type="button"
          onClick={onSelectFtp}
          className={cn(
            "shrink-0 rounded-full px-2.5 py-1 text-xs",
            ftpTab ? "bg-secondary font-medium" : "text-muted-foreground",
          )}
          title="Browse FTP (one folder at a time); search uses search catalog"
        >
          FTP
        </button>
      </div>

      <div className="flex shrink-0 items-center gap-0.5 overflow-x-auto px-2 pb-2 text-xs">
        <button
          type="button"
          onClick={onHome}
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary"
          aria-label={ftpTab ? "FTP root" : "Media root"}
        >
          <Home className="size-3.5" />
        </button>
        {segments.map((seg, i) => (
          <span key={i} className="flex items-center gap-0.5">
            <ChevronRight className="size-3 text-muted-foreground" />
            <button
              type="button"
              onClick={() => onCrumb(i)}
              className="max-w-[8rem] truncate rounded-md px-1.5 py-1 hover:bg-secondary"
            >
              {seg}
            </button>
          </span>
        ))}
      </div>
    </>
  );
}
