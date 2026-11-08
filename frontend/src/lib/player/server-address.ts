// Every boundary Python's `str.splitlines` knows, which the backend checks against.
// eslint-disable-next-line no-control-regex -- the file separators are among them
const LINE_BREAK = /[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/;

/** Split `host:port` the way the backend's `parse_server_address` does; `null` when invalid. */
export function parseServerAddress(raw: string): { host: string; port: number } | null {
  const value = raw.trim();
  if (LINE_BREAK.test(value)) return null;
  const sep = value.lastIndexOf(":");
  if (sep < 0) return null;
  const host = value.slice(0, sep).trim();
  const portText = value.slice(sep + 1).trim();
  if (!host || !/^\d+$/.test(portText)) return null;
  const port = Number(portText);
  if (port < 1 || port > 65535) return null;
  return { host, port };
}
