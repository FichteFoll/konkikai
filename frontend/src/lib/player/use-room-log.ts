import { useEffect, useState } from "react";
import { konkikaiApi } from "@/lib/player/api";
import { shouldPollTopic, subscribePollState, subscribeTopic } from "@/lib/player/event-stream";
import { createLatestSender } from "@/lib/player/latest-sender";

const LOG_LINES = 80;

/**
 * The latest lines of the room log, fetched while the calling component is mounted.
 * The `log` topic only says that there are new lines; without the stream, it polls.
 */
export function useRoomLog(): string[] {
  const [log, setLog] = useState<string[]>([]);

  useEffect(() => {
    let cancelled = false;
    let intervalId: number | undefined;
    const load = async () => {
      if (cancelled) return;
      const r = await konkikaiApi.roomLog(LOG_LINES);
      if (!cancelled && r.ok) setLog(r.log);
    };
    // A burst of lines causes at most one fetch in flight and one after it.
    const requestLoad = createLatestSender<void>(load, () => false);
    let ready = false;
    const syncPolling = () => {
      const poll = shouldPollTopic("log");
      if (!poll && intervalId !== undefined) {
        window.clearInterval(intervalId);
        intervalId = undefined;
      } else if (poll && intervalId === undefined) {
        intervalId = window.setInterval(requestLoad, 3000);
        // Polling resumes after the page was hidden: catch up right away.
        if (ready) requestLoad();
      }
    };
    requestLoad();
    syncPolling();
    ready = true;
    // Whatever the event's `seq`: after a backend restart the counter starts over.
    const unsubscribeTopic = subscribeTopic("log", () => requestLoad());
    const unsubscribeOpen = subscribePollState(syncPolling);
    return () => {
      cancelled = true;
      unsubscribeTopic();
      unsubscribeOpen();
      window.clearInterval(intervalId);
    };
  }, []);

  return log;
}
