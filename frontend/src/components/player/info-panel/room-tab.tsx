import { RoomCard } from "@/components/player/room-users";
import { useRoomSnapshot } from "@/lib/player/use-room-snapshot";

/** The room card without your own file, which now playing already shows; no join controls and log. */
export function RoomTab() {
  const room = useRoomSnapshot(true);
  return (
    <div className="flex flex-col p-3">
      <RoomCard
        users={room.users}
        lastPause={room.lastPause}
        location={{ server: room.server, room: room.name, connected: room.connected }}
        showSharedFile={false}
      />
    </div>
  );
}
