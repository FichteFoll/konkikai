import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { RoomJoinControl } from "@/components/player/room-join-control";
import { RoomCard } from "@/components/player/room-users";
import { Button } from "@/components/ui/button";
import { konkikaiApi } from "@/lib/player/api";
import type { RoomSnapshot } from "@/lib/player/use-room-snapshot";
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
      <RoomCard
        users={room.users}
        lastPause={room.lastPause}
        showSharedFile
      />
    </div>
  );
}

const DISMISSED_MOTD_KEY = "konkikai-dismissed-motd";

function loadDismissedMotd(): string | null {
  try {
    return localStorage.getItem(DISMISSED_MOTD_KEY);
  } catch {
    return null;
  }
}

/** The server's MOTD until it is dismissed; a different MOTD shows again. */
function RoomMotd({ motd }: { motd: string }) {
  const [dismissed, setDismissed] = useState(loadDismissedMotd);
  if (dismissed === motd) return null;

  const dismiss = () => {
    setDismissed(motd);
    try {
      localStorage.setItem(DISMISSED_MOTD_KEY, motd);
    } catch {
      /* private mode / quota: the dismissal just is not remembered */
    }
  };

  return (
    <div className="shrink-0 rounded-xl border border-border border-l-4 border-l-muted-foreground bg-secondary/40 p-4">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-sm font-medium">Message of the day</h3>
        <Button
          type="button"
          size="icon"
          variant="ghost"
          className="-my-1 size-7 text-muted-foreground"
          aria-label="Dismiss message of the day"
          title="Dismiss"
          onClick={dismiss}
        >
          <X className="size-4" />
        </Button>
      </div>
      <p className="max-h-32 overflow-y-auto whitespace-pre-wrap break-words text-xs text-muted-foreground">
        {motd}
      </p>
    </div>
  );
}
