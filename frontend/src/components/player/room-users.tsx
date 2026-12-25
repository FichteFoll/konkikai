import { RoomSyncStatus } from "@/components/player/room-sync-status";
import type { konkikaiApi } from "@/lib/player/api";
import { formatTime } from "@/lib/player/format";
import { formatRoomAddress } from "@/lib/player/room-address";
import { formatFileFacts, roomCardModel, type RoomChip } from "@/lib/player/room-card";
import { cn } from "@/lib/utils";

type RoomPayload = Awaited<ReturnType<typeof konkikaiApi.room>>;
export type RoomUser = RoomPayload["users"][number];
export type LastPause = NonNullable<RoomPayload["last_pause"]>;

type Facts = { duration: number | null; size: number | null };

/** The raw seconds and bytes behind formatted facts, for their tooltip. */
function rawFactsTitle({ duration, size }: Facts): string | undefined {
  const parts = [
    duration != null ? `${Math.round(duration)} s` : null,
    size != null ? `${size.toLocaleString()} bytes` : null,
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : undefined;
}

/**
 * The Syncplay room in one card: its address, the users as chips with their play state,
 * the files that differ, and a footer with the last pause and the latest sync line.
 * `showSharedFile` adds your own file once above the chips;
 * the remote UI leaves it out, since now playing shows it.
 * `location` shows the room's address in the head; the host UI leaves it out,
 * since its join control above the card shows the room.
 */
export function RoomCard({
  users,
  lastPause,
  location,
  showSharedFile,
}: {
  users: RoomUser[];
  lastPause: LastPause | null;
  location?: { server: string | undefined; room: string; connected: boolean };
  showSharedFile: boolean;
}) {
  const model = roomCardModel(users, { showSharedFile });
  return (
    <div className="shrink-0 rounded-md border border-border bg-card">
      <div className={cn("flex items-baseline gap-2 px-3.5 pt-2.5", !model.shared && "pb-2.5")}>
        <h3 className="shrink-0 text-[15px] font-black">Users in room</h3>
        <span className="shrink-0 font-bold text-muted-foreground">{users.length}</span>
        {location ? <RoomLocation {...location} /> : null}
      </div>
      {model.shared ? (
        <div className="grid items-start gap-x-4 gap-y-1 px-3.5 pt-2 pb-2.5 text-[13px] sm:grid-cols-[1fr_auto]">
          <span className="[overflow-wrap:anywhere]">{model.shared.file}</span>
          <span className="whitespace-nowrap text-muted-foreground" title={rawFactsTitle(model.shared)}>
            {formatFileFacts(model.shared)}
          </span>
        </div>
      ) : null}
      {model.chips.length === 0 ? (
        <p className="px-3.5 pb-3 text-xs text-muted-foreground">No peers yet (or still connecting).</p>
      ) : (
        <ul className="flex flex-wrap gap-1.5 px-3.5 pb-3">
          {model.chips.map((chip) => (
            <UserChip key={chip.name} chip={chip} />
          ))}
        </ul>
      )}
      {model.others.length ? (
        <ul className="grid gap-1.5 px-3.5 pb-3">
          {model.others.map((other) => (
            <li
              key={other.name}
              className="grid items-baseline gap-x-2.5 gap-y-1 border-l-[3px] border-al-red py-0.5 pl-2.5 text-[13px] sm:grid-cols-[auto_1fr_auto]"
            >
              <span className="font-bold text-al-red">{other.name}</span>
              <span className="[overflow-wrap:anywhere]">{other.file}</span>
              <span className="whitespace-nowrap text-muted-foreground" title={rawFactsTitle(other)}>
                {formatFileFacts(other)}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
      <div className="flex flex-wrap gap-x-4 gap-y-0.5 border-t border-border px-3.5 py-1.5 text-xs text-fg-subtle">
        {lastPause ? <LastPauseLine pause={lastPause} /> : null}
        {/* `shrink` overrides the line's own `shrink-0`, so it truncates in this row instead of overflowing. */}
        <RoomSyncStatus className="ml-auto min-w-0 shrink" />
      </div>
    </div>
  );
}

function RoomLocation({
  server,
  room,
  connected,
}: {
  server: string | undefined;
  room: string;
  connected: boolean;
}) {
  const inRoom = connected && !!room;
  const address = server ? formatRoomAddress({ server, room }) : room;
  return (
    <span
      className="ml-auto min-w-0 truncate font-mono text-[13px] text-muted-foreground"
      title={inRoom ? address : undefined}
    >
      {inRoom ? address : "Not in a room"}
    </span>
  );
}

function UserChip({ chip }: { chip: RoomChip }) {
  return (
    <li
      className={cn(
        "inline-flex h-7 items-center gap-1.5 rounded-sm border border-border px-2.5 text-[13px]",
        chip.otherFile && "border-al-red",
      )}
      title={chip.otherFile ? "Plays another file" : undefined}
    >
      <span className={cn("font-bold", chip.otherFile && "text-al-red")}>
        {chip.name}
        {chip.isSelf ? <span className="font-normal text-muted-foreground"> (you)</span> : null}
      </span>
      {chip.state ? (
        <span className="inline-flex items-center gap-1.5 text-muted-foreground">
          <span
            className={cn(
              "size-[7px] rounded-full",
              chip.state === "playing" ? "bg-playing" : "bg-fg-subtle",
            )}
            aria-hidden
          />
          {chip.state}
        </span>
      ) : null}
      {chip.note ? (
        <span
          className="text-xs text-warn"
          title={rawFactsTitle({ duration: chip.noteDuration, size: chip.noteSize })}
        >
          {chip.note}
        </span>
      ) : null}
    </li>
  );
}

function LastPauseLine({ pause }: { pause: LastPause }) {
  const at = new Date(pause.at * 1000);
  return (
    <p>
      Last paused by <span className="font-bold text-muted-foreground">{pause.by}</span> at{" "}
      <span className="font-mono">{formatTime(pause.position)}</span>
      <span title={at.toLocaleString()}>
        {" "}
        · {at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
      </span>
    </p>
  );
}
