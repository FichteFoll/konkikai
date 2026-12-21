import { useEffect, useState } from "react";
import type { LastPause, RoomUser } from "@/components/player/room-users";
import { konkikaiApi } from "@/lib/player/api";
import { shouldPollTopic, subscribePollState, subscribeTopic } from "@/lib/player/event-stream";

type RoomPayload = Awaited<ReturnType<typeof konkikaiApi.room>>;

export type RoomSnapshot = {
  users: RoomUser[];
  lastPause: LastPause | null;
  motd: string | null;
  log: string[];
  name: string;
  server: string | undefined;
  connected: boolean;
  /** False until the first snapshot arrived. */
  loaded: boolean;
};

const EMPTY_ROOM: RoomSnapshot = {
  users: [],
  lastPause: null,
  motd: null,
  log: [],
  name: "",
  server: undefined,
  connected: false,
  loaded: false,
};

/** Room users, last pause, MOTD and log, streamed when possible, else polled; idle while disabled. */
export function useRoomSnapshot(enabled: boolean): RoomSnapshot {
  const [room, setRoom] = useState<RoomSnapshot>(EMPTY_ROOM);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    let intervalId: number | undefined;
    const apply = (r: RoomPayload | undefined) => {
      if (cancelled || !r?.ok) return;
      setRoom((prev) => ({
        users: Array.isArray(r.users) ? r.users : [],
        lastPause: r.last_pause ?? null,
        motd: r.motd || null,
        log: Array.isArray(r.log) ? r.log : [],
        name: typeof r.room === "string" ? r.room : prev.name,
        server: r.server || prev.server,
        connected: !!r.connected,
        loaded: true,
      }));
    };
    const tick = () => {
      void konkikaiApi.room(80).then(apply, () => {});
    };
    let ready = false;
    const syncPolling = () => {
      const poll = shouldPollTopic("room");
      if (!poll && intervalId !== undefined) {
        window.clearInterval(intervalId);
        intervalId = undefined;
      } else if (poll && intervalId === undefined) {
        intervalId = window.setInterval(tick, 3000);
        // Polling resumes after the page was hidden: catch up right away.
        if (ready) tick();
      }
    };
    // Unconditional: a snapshot streamed before this effect subscribed is lost,
    // and the backend does not resend an unchanged room.
    tick();
    syncPolling();
    ready = true;
    const unsubscribeTopic = subscribeTopic("room", (data) => apply(data as RoomPayload));
    const unsubscribeOpen = subscribePollState(syncPolling);
    return () => {
      cancelled = true;
      unsubscribeTopic();
      unsubscribeOpen();
      window.clearInterval(intervalId);
    };
  }, [enabled]);

  return room;
}
