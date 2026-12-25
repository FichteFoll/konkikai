import { useEffect, useState } from "react";
import { konkikaiApi } from "@/lib/player/api";
import {
  isPageHidden,
  shouldPollTopic,
  subscribePollState,
  subscribeTopic,
} from "@/lib/player/event-stream";
import { formatTime } from "@/lib/player/format";
import { cn } from "@/lib/utils";

type SyncPayload = Awaited<ReturnType<typeof konkikaiApi.roomSync>>;

/** A ping older than this means the room connection stalled; only then is its age shown. */
const STALE_PING_S = 10;

function formatDrift(seconds: number) {
  return `${seconds >= 0 ? "+" : "-"}${Math.abs(seconds).toFixed(2)}s`;
}

/** The latest Syncplay ping exchange in one muted line: room playhead and its source, our reply, drift. */
export function RoomSyncStatus({ className }: { className?: string }) {
  const [sync, setSync] = useState<SyncPayload | null>(null);
  /** `performance.now()` at which `sync` arrived, to age it without the backend. */
  const [receivedAt, setReceivedAt] = useState(0);
  const [now, setNow] = useState(() => performance.now());

  useEffect(() => {
    let cancelled = false;
    let intervalId: number | undefined;
    const apply = (r: SyncPayload | undefined) => {
      if (cancelled || !r) return;
      setSync(r);
      setReceivedAt(performance.now());
    };
    const tick = () => {
      void konkikaiApi.roomSync().then(apply, () => {});
    };
    let ready = false;
    const syncPolling = () => {
      const poll = shouldPollTopic("sync");
      if (!poll && intervalId !== undefined) {
        window.clearInterval(intervalId);
        intervalId = undefined;
      } else if (poll && intervalId === undefined) {
        intervalId = window.setInterval(tick, 3000);
        // Polling resumes after the page was hidden: catch up right away.
        if (ready) tick();
      }
    };
    tick();
    syncPolling();
    ready = true;
    const unsubscribeTopic = subscribeTopic("sync", (data) => apply(data as SyncPayload));
    const unsubscribeOpen = subscribePollState(syncPolling);
    return () => {
      cancelled = true;
      unsubscribeTopic();
      unsubscribeOpen();
      window.clearInterval(intervalId);
    };
  }, []);

  // Keeps the ping age current between pings
  useEffect(() => {
    let id: number | undefined;
    const sync = () => {
      window.clearInterval(id);
      id = undefined;
      if (isPageHidden()) return;
      setNow(performance.now());
      id = window.setInterval(() => setNow(performance.now()), 1000);
    };
    sync();
    document.addEventListener("visibilitychange", sync);
    return () => {
      document.removeEventListener("visibilitychange", sync);
      window.clearInterval(id);
    };
  }, []);

  if (!sync?.ok || sync.room_position == null || sync.position == null) {
    return (
      <p className={cn("shrink-0 font-mono text-[10px] text-muted-foreground/60", className)}>
        no room ping yet
      </p>
    );
  }
  const age = (sync.age_s ?? 0) + Math.max(0, now - receivedAt) / 1000;
  const roomState = `${formatTime(sync.room_position)}${sync.room_paused ? " paused" : ""}`;
  const ourState = sync.paused ? "paused" : formatTime(sync.position);
  const stale = age >= STALE_PING_S;
  const parts = [
    // The server hands `setBy` to whichever user it took the room playhead from
    // (the one furthest behind), so it does not tell who paused or seeked.
    `room ${roomState}${sync.set_by ? ` from ${sync.set_by}` : ""}`,
    `we ${ourState}`,
    `Δ ${formatDrift(sync.position - sync.room_position)}`,
    sync.rtt != null ? `rtt ${Math.round(sync.rtt * 1000)}ms` : null,
    stale ? `ping ${Math.floor(age)}s ago` : null,
  ].filter(Boolean);
  const line = parts.join(" · ");
  return (
    <p
      className={cn(
        stale
          ? "shrink-0 truncate font-mono text-[10px] text-warn/80"
          : "shrink-0 truncate font-mono text-[10px] text-muted-foreground/60",
        className,
      )}
      title={`${line}\n\nLatest Syncplay ping: room playhead and the user the server took it from, our reply, their difference and the round trip`}
    >
      {line}
    </p>
  );
}
