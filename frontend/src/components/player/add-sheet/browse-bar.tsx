import { ChevronRight, Home, RefreshCw } from "lucide-react";
import { rootLabel } from "@/components/player/add-sheet/use-media-browser";
import { cn } from "@/lib/utils";

/** Tabs for the media roots and FTP, and the breadcrumbs of the open folder. */
export function BrowseBar({
  roots,
  rootIndex,
  ftpTab,
  showFtp = true,
  segments,
  onSelectRoot,
  onSelectFtp,
  onHome,
  onCrumb,
  onRefresh,
  refreshing,
}: {
  roots: string[];
  rootIndex: number;
  ftpTab: boolean;
  /** When false, the SFTP root tab is hidden. */
  showFtp?: boolean;
  segments: string[];
  onSelectRoot: (index: number) => void;
  onSelectFtp: () => void;
  onHome: () => void;
  onCrumb: (index: number) => void;
  onRefresh?: () => void;
  refreshing?: boolean;
}) {
  return (
    <>
      <div className="flex shrink-0 items-center gap-2 overflow-x-auto px-3 py-2">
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
        {showFtp ? (
          <button
            type="button"
            onClick={onSelectFtp}
            className={cn(
              "shrink-0 rounded-full px-2.5 py-1 text-xs",
              ftpTab ? "bg-secondary font-medium" : "text-muted-foreground",
            )}
            title="Browse SFTP (one folder at a time); search uses search catalog"
          >
            SFTP
          </button>
        ) : null}
      </div>

      <div className="flex shrink-0 items-center gap-0.5 px-2 pb-2 text-xs">
        <div className="flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto">
          <button
            type="button"
            onClick={onHome}
            className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary"
            aria-label={ftpTab ? "SFTP root" : "Media root"}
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
        {onRefresh && (
          <button
            type="button"
            onClick={onRefresh}
            disabled={refreshing}
            className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-secondary"
            aria-label="Refresh SFTP folder"
            title="Reload this folder from the server (clears the FTP folder cache)"
          >
            <RefreshCw className={cn("size-3.5", refreshing && "animate-spin")} />
          </button>
        )}
      </div>
    </>
  );
}
