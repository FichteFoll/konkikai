import { useEffect, useState } from "react";
import { AnilistAccounts } from "@/components/player/anilist-accounts";
import { RoomSyncStatus } from "@/components/player/room-sync-status";
import { RoomUsers, type RoomUser } from "@/components/player/room-users";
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
  const [roomLog, setRoomLog] = useState<string[]>([]);
  const roomLogRef = useStickToBottom<HTMLPreElement>(roomLog);
  const [roomName, setRoomName] = useState("");
  const [roomList, setRoomList] = useState<string[]>([]);
  const [roomEditing, setRoomEditing] = useState(false);
  const [lanRunning, setLanRunning] = useState(false);

  useEffect(() => {
    void playerctlApi.lanStatus().then(
      (s) => setLanRunning(!!s?.running),
      () => {},
    );
  }, []);

  // Room dropdown from syncplay.ini roomList
  useEffect(() => {
    const loadRooms = () => {
      void playerctlApi.syncplayRooms().then(
        (r) => {
          if (Array.isArray(r?.rooms)) setRoomList(r.rooms);
        },
        () => {},
      );
    };
    loadRooms();
    const rid = window.setInterval(loadRooms, 60000);
    return () => window.clearInterval(rid);
  }, []);

  // Room users + log, streamed when possible, else polled
  useEffect(() => {
    let cancelled = false;
    let intervalId: number | undefined;
    const apply = (r: RoomPayload | undefined) => {
      if (cancelled || !r?.ok) return;
      setRoomUsers(Array.isArray(r.users) ? r.users : []);
      setRoomLog(Array.isArray(r.log) ? r.log : []);
      if (!roomEditing && typeof r.room === "string") {
        setRoomName(r.room);
      }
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
  }, [roomEditing]);

  const joinRoom = (room: string) => {
    setRoomEditing(true);
    setRoomName(room);
    void playerctlApi
      .setSyncplayRoom(room)
      .then((r) => {
        if (r?.ok && typeof r.room === "string") {
          setRoomName(r.room);
          // Keep list complete after join
          setRoomList((prev) => (r.room && !prev.includes(r.room) ? [...prev, r.room] : prev));
        }
      })
      .finally(() => setRoomEditing(false));
  };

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
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-xs text-muted-foreground">Room</label>
          <select
            className="min-w-[10rem] flex-1 rounded-md border border-border bg-background px-2 py-1 font-mono text-sm"
            value={roomName || ""}
            onFocus={() => setRoomEditing(true)}
            onChange={(e) => joinRoom(e.target.value)}
            onBlur={() => {
              // Delay so onChange can finish before poll resumes overwriting
              window.setTimeout(() => setRoomEditing(false), 500);
            }}
          >
            <option value="">(offline)</option>
            {roomList.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
            {roomName && !roomList.includes(roomName) ? (
              <option value={roomName}>{roomName}</option>
            ) : null}
          </select>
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
      <RoomUsers users={roomUsers} />
      <AnilistAccounts />
      <div className="flex min-h-0 flex-1 flex-col rounded-xl border border-border bg-secondary/40 p-4">
        <h3 className="mb-2 shrink-0 text-sm font-medium">Log</h3>
        <pre
          ref={roomLogRef}
          tabIndex={0}
          data-room-log
          className="min-h-0 flex-1 overflow-y-auto focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-muted-foreground"
        >
          {roomLog.length ? roomLog.join("\n") : "—"}
        </pre>
        <RoomSyncStatus />
      </div>
    </div>
  );
}
