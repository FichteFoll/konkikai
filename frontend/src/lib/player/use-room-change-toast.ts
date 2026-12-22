import { useEffect, useRef } from "react";
import { toast } from "sonner";
import { roomChangeMessage, type RoomTarget } from "@/lib/player/room-change";
import type { RoomSnapshot } from "@/lib/player/use-room-snapshot";

/** Toasts when the host switches the room or server; the first snapshot only sets the baseline. */
export function useRoomChangeToast(room: RoomSnapshot, enabled: boolean) {
  const previous = useRef<RoomTarget | null>(null);
  const { loaded, name, server } = room;

  useEffect(() => {
    if (!enabled || !loaded) return;
    const next = { name, server };
    const message = previous.current && roomChangeMessage(previous.current, next);
    previous.current = next;
    if (message) toast(message);
  }, [enabled, loaded, name, server]);
}
