import { useEffect, useState } from "react";
import { AnilistAccounts } from "@/components/player/anilist-accounts";
import { RoomJoinControl } from "@/components/player/room-join-control";
import { RoomSyncStatus } from "@/components/player/room-sync-status";
import { RoomUsers, type LastPause, type RoomUser } from "@/components/player/room-users";
import { playerctlApi } from "@/lib/player/api";
import {
  isStreamOpen,
  streamHasTopic,
  subscribeOpen,
  subscribeTopic,
} from "@/lib/player/event-stream";
import { useStickToBottom } from "@/lib/player/use-stick-to-bottom";

type RoomPayload = Awaited<ReturnType<typeof playerctlApi.room>>;

/** Local UI in place of the player chrome: room choice, LAN listener, room users and log. */
export function LocalRoomPanel() {
  const [roomUsers, setRoomUsers] = useState<RoomUser[]>([]);
  const [lastPause, setLastPause] = useState<LastPause | null>(null);
  const [roomLog, setRoomLog] = useState<string[]>([]);
  const roomLogRef = useStickToBottom<HTMLPreElement>(roomLog);
  const [roomName, setRoomName] = useState("");
  const [roomServer, setRoomServer] = useState<string | undefined>(undefined);
  const [lanRunning, setLanRunning] = useState(false);

  useEffect(() => {
    void playerctlApi.lanStatus().then(
      (s) => setLanRunning(!!s?.running),
      () => {},
    );
  }, []);

  // Room users + log, streamed when possible, else polled
  useEffect(() => {
    let cancelled = false;
    let intervalId: number | undefined;
    const apply = (r: RoomPayload | undefined) => {
      if (cancelled || !r?.ok) return;
      setRoomUsers(Array.isArray(r.users) ? r.users : []);
      setLastPause(r.last_pause ?? null);
      setRoomLog(Array.isArray(r.log) ? r.log : []);
      if (typeof r.room === "string") setRoomName(r.room);
      if (r.server) setRoomServer(r.server);
    };
    const tick = () => {
      void playerctlApi.room(80).then(apply, () => {});
    };
    const syncPolling = () => {
      const streamed = isStreamOpen() && streamHasTopic("room");
      if (streamed && intervalId !== undefined) {
        window.clearInterval(intervalId);
        intervalId = undefined;
      } else if (!streamed && intervalId === undefined) {
        intervalId = window.setInterval(tick, 3000);
      }
    };
    // Unconditional: a snapshot streamed before this effect subscribed is lost,
    // and the backend does not resend an unchanged room.
    tick();
    syncPolling();
    const unsubscribeTopic = subscribeTopic("room", (data) => apply(data as RoomPayload));
    const unsubscribeOpen = subscribeOpen(syncPolling);
    return () => {
      cancelled = true;
      unsubscribeTopic();
      unsubscribeOpen();
      window.clearInterval(intervalId);
    };
  }, []);

  const toggleLan = () => {
    void playerctlApi.lanStatus().then((s) => {
      const on = !!s?.running;
      void playerctlApi.setLan(!on).then((r) => setLanRunning(r?.ok ? !!r.running : false));
    });
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <div className="flex shrink-0 flex-col gap-2">
        <p className="text-xs text-muted-foreground">Local mode — control playback in mpv</p>
        <div className="flex flex-wrap items-end gap-2">
          <RoomJoinControl liveRoom={roomName} liveServer={roomServer} />
          <button
            type="button"
            aria-pressed={lanRunning}
            className={
              lanRunning
                ? "inline-flex items-center gap-1.5 rounded-md border border-playing/60 bg-playing/15 px-2 py-1 text-xs font-semibold text-playing"
                : "inline-flex items-center gap-1.5 rounded-md border border-border bg-secondary px-2 py-1 text-xs font-medium"
            }
            onClick={toggleLan}
          >
            {lanRunning ? (
              <span className="size-1.5 animate-pulse rounded-full bg-playing" aria-hidden />
            ) : null}
            {lanRunning ? "LAN :8080 on" : "LAN :8080 off"}
          </button>
        </div>
      </div>
      <RoomUsers users={roomUsers} lastPause={lastPause} />
      <AnilistAccounts />
      <div className="flex min-h-0 flex-1 flex-col rounded-xl border border-border bg-secondary/40 p-4">
        <h3 className="mb-2 shrink-0 text-sm font-medium">Log</h3>
        <pre
          ref={roomLogRef}
          tabIndex={0}
          data-room-log
          className="min-h-0 flex-1 overflow-y-auto focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-muted-foreground [contain:layout]"
        >
          {roomLog.length ? roomLog.join("\n") : "—"}
        </pre>
        <RoomSyncStatus />
      </div>
    </div>
  );
}
