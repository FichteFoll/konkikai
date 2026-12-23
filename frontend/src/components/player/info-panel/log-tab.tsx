import { RoomSyncStatus } from "@/components/player/room-sync-status";
import { useRoomSnapshot } from "@/lib/player/use-room-snapshot";
import { useStickToBottom } from "@/lib/player/use-stick-to-bottom";

/** The room log, pinned to its newest line, and the latest sync status below it. */
export function LogTab() {
  const { log } = useRoomSnapshot(true);
  const logRef = useStickToBottom<HTMLPreElement>(log);
  return (
    <div className="flex min-h-0 flex-1 flex-col p-3">
      <pre
        ref={logRef}
        tabIndex={0}
        data-room-log
        className="min-h-0 flex-1 overflow-y-auto focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-muted-foreground [contain:layout]"
      >
        {log.length ? log.join("\n") : "—"}
      </pre>
      <RoomSyncStatus />
    </div>
  );
}
