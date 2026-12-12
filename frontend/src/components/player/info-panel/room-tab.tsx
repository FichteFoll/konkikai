import { RoomSyncStatus } from "@/components/player/room-sync-status";
import { RoomUsers } from "@/components/player/room-users";
import { useRoomSnapshot } from "@/lib/player/use-room-snapshot";

/** The room's users and the latest sync status, without join controls and log. */
export function RoomTab() {
  const room = useRoomSnapshot(true);
  return (
    <div className="flex flex-col p-3">
      <RoomUsers users={room.users} lastPause={room.lastPause} variant="plain" />
      <RoomSyncStatus />
    </div>
  );
}
