import { useEffect, useState } from "react";
import { AnilistAccounts } from "@/components/player/anilist-accounts";
import { RoomJoinControl } from "@/components/player/room-join-control";
import { RoomSyncStatus } from "@/components/player/room-sync-status";
import { RoomUsers } from "@/components/player/room-users";
import { Button } from "@/components/ui/button";
import { konkikaiApi } from "@/lib/player/api";
import type { RoomSnapshot } from "@/lib/player/use-room-snapshot";
import { useStickToBottom } from "@/lib/player/use-stick-to-bottom";
import { cn } from "@/lib/utils";

/** Local UI in place of the player chrome: room choice, LAN listener, the server's MOTD and room users. */
export function LocalRoomPanel({ room }: { room: RoomSnapshot }) {
  const [lanRunning, setLanRunning] = useState(false);

  useEffect(() => {
    void konkikaiApi.lanStatus().then(
      (s) => setLanRunning(!!s?.running),
      () => {},
    );
  }, []);

  const toggleLan = () => {
    void konkikaiApi.lanStatus().then((s) => {
      const on = !!s?.running;
      void konkikaiApi.setLan(!on).then((r) => setLanRunning(r?.ok ? !!r.running : false));
    });
  };

  return (
    <div className="flex shrink-0 flex-col gap-4">
      <div className="flex flex-col gap-2">
        <p className="text-xs text-muted-foreground">Local mode — control playback in mpv</p>
        <div className="flex flex-wrap items-end gap-2">
          <RoomJoinControl liveRoom={room.name} liveServer={room.server} />
          <Button
            type="button"
            size="sm"
            variant="outline"
            aria-pressed={lanRunning}
            className={cn(lanRunning && "bg-playing/15 text-playing hover:bg-playing/25")}
            onClick={toggleLan}
          >
            {lanRunning ? (
              <span className="size-1.5 animate-pulse rounded-full bg-playing" aria-hidden />
            ) : null}
            {lanRunning ? "LAN :8080 on" : "LAN :8080 off"}
          </Button>
        </div>
      </div>
      {room.motd ? <RoomMotd motd={room.motd} /> : null}
      <RoomUsers users={room.users} lastPause={room.lastPause} />
    </div>
  );
}

function RoomMotd({ motd }: { motd: string }) {
  return (
    <div className="shrink-0 rounded-xl border border-border bg-secondary/40 p-4">
      <h3 className="mb-2 text-sm font-medium">Message of the day</h3>
      <p className="max-h-32 overflow-y-auto whitespace-pre-wrap break-words text-xs text-muted-foreground">
        {motd}
      </p>
    </div>
  );
}

/** Local UI below the room panel, or below the playlist in single-column mode: AniList accounts and log. */
export function LocalRoomActivity({ log }: { log: string[] }) {
  const roomLogRef = useStickToBottom<HTMLPreElement>(log);
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <AnilistAccounts />
      <div className="flex min-h-0 flex-1 flex-col rounded-xl border border-border bg-secondary/40 p-4">
        <h3 className="mb-2 shrink-0 text-sm font-medium">Log</h3>
        <pre
          ref={roomLogRef}
          tabIndex={0}
          data-room-log
          className="min-h-0 flex-1 overflow-y-auto focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-muted-foreground [contain:layout]"
        >
          {log.length ? log.join("\n") : "—"}
        </pre>
        <RoomSyncStatus />
      </div>
    </div>
  );
}
