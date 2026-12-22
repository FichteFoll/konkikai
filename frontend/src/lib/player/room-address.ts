/**
 * Syncplay rooms as one `host[:port]/room` address, as the join control and the remote UI show them.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */

export const DEFAULT_SYNCPLAY_PORT = 8999;

/** A server and a room on it; the server is always the normalized `host:port`. */
export type RecentRoom = { server: string; room: string };

export const ROOM_ADDRESS_ERROR = "Expected host[:port]/room";

// Every boundary Python's `str.splitlines` knows, which the backend checks against.
// eslint-disable-next-line no-control-regex -- the file separators are among them
const LINE_BREAK = /[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/;

const DEFAULT_PORT_SUFFIX = `:${DEFAULT_SYNCPLAY_PORT}`;

/** `host:port/room`, without the port when it is the default one. */
export function formatRoomAddress(pair: RecentRoom): string {
  const server = pair.server.endsWith(DEFAULT_PORT_SUFFIX)
    ? pair.server.slice(0, -DEFAULT_PORT_SUFFIX.length)
    : pair.server;
  return `${server}/${pair.room}`;
}

/**
 * Split a typed `host[:port]/room` at its first `/`; `null` when invalid.
 * The room may contain `/`, `#`, `@` and `:`, as managed rooms (`+name:hash`) do.
 */
export function parseRoomAddress(raw: string): RecentRoom | null {
  const value = raw.trim();
  if (LINE_BREAK.test(value)) return null;
  const slash = value.indexOf("/");
  if (slash < 0) return null;
  const room = value.slice(slash + 1).trim();
  const server = parseServer(value.slice(0, slash).trim());
  if (!room || !server) return null;
  return { server, room };
}

function parseServer(text: string): string | null {
  const sep = text.lastIndexOf(":");
  const host = (sep < 0 ? text : text.slice(0, sep)).trim();
  if (!host) return null;
  if (sep < 0) return `${host.toLowerCase()}:${DEFAULT_SYNCPLAY_PORT}`;
  const portText = text.slice(sep + 1).trim();
  if (!/^\d+$/.test(portText)) return null;
  const port = Number(portText);
  if (port < 1 || port > 65535) return null;
  return `${host.toLowerCase()}:${port}`;
}

/**
 * The pairs to offer for `query`: all of them until the input was edited,
 * then those whose displayed address contains the query, ignoring case.
 */
export function filterRecentRooms(pairs: RecentRoom[], query: string, edited: boolean): RecentRoom[] {
  const needle = query.trim().toLowerCase();
  if (!edited || !needle) return pairs;
  return pairs.filter((pair) => formatRoomAddress(pair).toLowerCase().includes(needle));
}
