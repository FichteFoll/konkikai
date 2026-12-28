import { useEffect } from "react";
import type { InfoPanelLayout } from "@/lib/player/info-tabs";
import { useRoomLog } from "@/lib/player/use-room-log";
import { useStickToBottom } from "@/lib/player/use-stick-to-bottom";
import { cn } from "@/lib/utils";

/** The "[14:13:36] " prefix of a log line. */
const TIMESTAMP = /^\[[^\]]*\] /;

/**
 * The room log, pinned to its newest line.
 * It always scrolls by itself instead of growing the page:
 * it takes the free height on the host and on narrow remotes, there at least a good part of the screen,
 * and is capped in the wide column, which has no free height to take.
 */
export function LogTab({ layout }: { layout: InfoPanelLayout }) {
  const log = useRoomLog();
  const logRef = useStickToBottom<HTMLDivElement>(log);
  useEffect(() => {
    // On short screens the page is still taller than the viewport. Only the pinned controls
    // follow the log, so the end of the page shows its newest line right above them.
    if (layout === "narrow") window.scrollTo(0, document.documentElement.scrollHeight);
  }, [layout]);
  const scroller = (
    <div className="flex min-h-0 flex-1 flex-col p-3">
      <div
        ref={logRef}
        tabIndex={0}
        data-room-log
        className={cn(
          "min-h-0 flex-1 overflow-y-auto focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring whitespace-pre-wrap wrap-anywhere font-mono text-[11px] leading-relaxed text-muted-foreground [contain:layout]",
          layout === "wide" && "max-h-[50dvh]",
        )}
      >
        {log.length ? log.map((line, i) => <LogLine key={i} line={line} />) : "—"}
      </div>
    </div>
  );
  if (layout !== "narrow") return scroller;
  // Out of the flow, as its lines would otherwise count towards the height of the page,
  // which pushes the newest one below the pinned controls.
  // `svh`, so that the height does not jump when the browser hides its address bar.
  return (
    <div className="relative min-h-[max(8rem,40svh)] flex-1">
      <div className="absolute inset-0 flex flex-col">{scroller}</div>
    </div>
  );
}

/** One log line, its wrapped continuation indented by the width of its timestamp. */
function LogLine({ line }: { line: string }) {
  // The log is monospaced, so the prefix's length in `ch` is its width.
  const indent = `${TIMESTAMP.exec(line)?.[0].length ?? 0}ch`;
  return <div style={{ paddingLeft: indent, textIndent: `-${indent}` }}>{line}</div>;
}
