/**
 * The toast the remote UI shows when the host switches rooms.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */

import { formatRoomAddress } from "./room-address.ts";

export type RoomTarget = { name: string; server: string | undefined };

/**
 * The message for a change from `prev` to `next`, or null when the room and server
 * are unchanged. Connection drops keep the room, so reconnects stay silent.
 */
export function roomChangeMessage(prev: RoomTarget, next: RoomTarget): string | null {
  if (prev.name === next.name && prev.server === next.server) return null;
  if (!next.name) return "The host left the room";
  return next.server
    ? `The host joined ${formatRoomAddress({ server: next.server, room: next.name })}`
    : `The host joined ${next.name}`;
}
