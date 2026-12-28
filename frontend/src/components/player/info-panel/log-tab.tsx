import { useRoomLog } from "@/lib/player/use-room-log";
import { useStickToBottom } from "@/lib/player/use-stick-to-bottom";
import { cn } from "@/lib/utils";

/** The "[14:13:36] " prefix of a log line. */
const TIMESTAMP = /^\[[^\]]*\] /;

/**
 * The room log, pinned to its newest line.
 * It takes the height of a panel that `fillsHeight`, and is capped otherwise,
 * so that it still scrolls by itself instead of growing the page.
 */
export function LogTab({ fillsHeight }: { fillsHeight: boolean }) {
  const log = useRoomLog();
  const logRef = useStickToBottom<HTMLDivElement>(log);
  return (
    <div className="flex min-h-0 flex-1 flex-col p-3">
      <div
        ref={logRef}
        tabIndex={0}
        data-room-log
        className={cn(
          "min-h-0 flex-1 overflow-y-auto focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-muted-foreground [contain:layout]",
          !fillsHeight && "max-h-[50dvh]",
        )}
      >
        {log.length ? log.map((line, i) => <LogLine key={i} line={line} />) : "—"}
      </div>
    </div>
  );
}

/** One log line, its wrapped continuation indented by the width of its timestamp. */
function LogLine({ line }: { line: string }) {
  // The log is monospaced, so the prefix's length in `ch` is its width.
  const indent = `${TIMESTAMP.exec(line)?.[0].length ?? 0}ch`;
  return <div style={{ paddingLeft: indent, textIndent: `-${indent}` }}>{line}</div>;
}
