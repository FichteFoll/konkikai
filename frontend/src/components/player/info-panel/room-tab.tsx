import { RoomSyncStatus } from "@/components/player/room-sync-status";
import { RoomUsers } from "@/components/player/room-users";
import { formatRoomAddress } from "@/lib/player/room-address";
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

/** The host's room as `host[:port]/room`; only the host can change it. */
function RoomHeading({ room }: { room: RoomSnapshot }) {
  if (!room.connected || !room.name) {
    return <p className="text-sm text-muted-foreground">Not in a room</p>;
  }
  const address = room.server ? formatRoomAddress({ server: room.server, room: room.name }) : room.name;
  return <p className="truncate font-mono text-sm">{address}</p>;
}
