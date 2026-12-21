import { RoomSyncStatus } from "@/components/player/room-sync-status";
import { RoomUsers } from "@/components/player/room-users";
import { useRoomSnapshot, type RoomSnapshot } from "@/lib/player/use-room-snapshot";

/** The room, its users and the latest sync status, without join controls and log. */
export function RoomTab() {
  const room = useRoomSnapshot(true);
  return (
    <div className="flex flex-col gap-3 p-3">
      <RoomHeading room={room} />
      <RoomUsers users={room.users} lastPause={room.lastPause} variant="plain" />
      <RoomSyncStatus />
    </div>
  );
}

/** The room and server the host is in; only the host can change them. */
function RoomHeading({ room }: { room: RoomSnapshot }) {
  if (!room.connected || !room.name) {
    return <p className="text-sm text-muted-foreground">Not in a room</p>;
  }
  return (
    <p className="flex min-w-0 items-baseline gap-2 text-sm">
      <span className="truncate font-medium">{room.name}</span>
      {room.server ? (
        <span className="truncate font-mono text-xs text-muted-foreground">{room.server}</span>
      ) : null}
    </p>
  );
}
