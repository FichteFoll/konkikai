import { konkikaiApi, type SaveResult } from "./api";

/** Dispatched on `window` after this client changed the saved servers or rooms. */
export const SYNCPLAY_LISTS_CHANGED = "konkikai-syncplay-lists";

const announceOnSuccess = <T extends { ok: boolean }>(result: T): T => {
  if (result.ok) window.dispatchEvent(new Event(SYNCPLAY_LISTS_CHANGED));
  return result;
};

export async function saveSyncplayServers(
  servers: string[],
): Promise<SaveResult<{ servers: string[] }>> {
  return announceOnSuccess(await konkikaiApi.setSyncplayServers(servers));
}

export async function saveSyncplayRooms(rooms: string[]): Promise<SaveResult<{ rooms: string[] }>> {
  return announceOnSuccess(await konkikaiApi.setSyncplayRooms(rooms));
}
