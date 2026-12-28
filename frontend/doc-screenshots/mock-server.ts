/**
 * A stand-in for the konkikai backend that serves the built SPA and answers
 * the API from the fixed state in `fixtures.ts`, for the documentation screenshots.
 *
 * Only the requests that affect the captured views get fixtures; other GETs
 * get the empty shape the backend returns without data, POSTs `{"ok": true}`.
 * Uses Node's own `http` module, so the screenshots need no runtime dependency.
 */
import { readFile } from "node:fs/promises";
import http from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { StreamTopic } from "../src/lib/player/event-stream.ts";
import * as fixtures from "./fixtures.ts";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const DIST = path.resolve(HERE, "../dist-spa");
const ASSETS = path.resolve(HERE, "assets");

/** The topics of `/api/events`, in the order `_register_event_topics` registers them. */
const STREAM_TOPICS = [
  "playlist",
  "anilist",
  "room",
  "log",
  "sync",
  "downloads",
  "notifications",
  "status",
  "tracks",
  "chapters",
  "parsing",
  "subplaylists",
] as const satisfies readonly StreamTopic[];

const TOPIC_VALUES: Record<(typeof STREAM_TOPICS)[number], unknown> = {
  playlist: fixtures.PLAYLIST,
  anilist: { rev: 1, watchEnabled: true, listRev: 1, mappingRev: 1 },
  room: fixtures.ROOM_STATE,
  log: { seq: 1 },
  sync: fixtures.ROOM_SYNC,
  downloads: fixtures.DOWNLOADS,
  notifications: { seq: fixtures.NOTIFICATIONS.seq },
  status: fixtures.STATUS,
  tracks: fixtures.TRACKS,
  chapters: fixtures.CHAPTERS,
  parsing: { rev: 1 },
  subplaylists: fixtures.SUBPLAYLISTS,
};

/** Same as `KEEPALIVE_S` in `backend/konkikai/web/events.py`. */
const KEEPALIVE_MS = 15_000;

const CONTENT_TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".json": "application/json",
  ".webmanifest": "application/manifest+json",
  ".mp3": "audio/mpeg",
  ".ogg": "audio/ogg",
  ".woff2": "font/woff2",
};

type Json = Record<string, unknown>;

/** GETs answered with fixtures; the `local` flag only changes the capabilities. */
function getRoutes(local: boolean): Record<string, () => unknown> {
  return {
    "/api/capabilities": () => ({
      ok: true,
      local,
      can_open_url: local,
      platform: "linux",
      lan: { running: true, port: 8080 },
      ...(local ? { loopback_port: 5000 } : {}),
    }),
    "/api/status": () => fixtures.STATUS,
    "/api/syncplay_playlist": () => ({
      playlist: fixtures.PLAYLIST.playlist,
      displays: fixtures.PLAYLIST.displays,
    }),
    "/api/syncplay_current": () => ({ current_item: fixtures.PLAYLIST.current_item }),
    "/api/mpv/chapters": () => fixtures.CHAPTERS,
    "/api/mpv/tracks": () => fixtures.TRACKS,
    "/api/room": () => fixtures.ROOM_STATE,
    "/api/room/log": () => fixtures.ROOM_LOG,
    "/api/room/sync": () => fixtures.ROOM_SYNC,
    "/api/lan": () => ({
      ok: true,
      running: true,
      port: 8080,
      ...(local ? { addresses: ["192.168.1.20"] } : {}),
    }),
    "/api/settings": () => fixtures.SETTINGS,
    "/api/ftp/password": () => ({ ok: true, saved: true }),
    "/api/syncplay_room": () => fixtures.SYNCPLAY_ROOM,
    "/api/syncplay_recent_rooms": () => fixtures.SYNCPLAY_RECENT_ROOMS,
    "/api/syncplay_name": () => ({ ok: true, name: fixtures.SELF_NAME, configured: fixtures.SELF_NAME }),
    "/api/import_syncplay": () => ({ ok: true, available: false, configured: true }),
    "/api/notifications": () => fixtures.NOTIFICATIONS,
    "/api/ftp/downloads": () => fixtures.DOWNLOADS,
    "/api/trusted_domains": () => ({ ok: true, only_trusted: true, domains: ["youtube.com"] }),
    "/api/link_titles": () => ({ ok: true, enabled: true, hosts: ["youtube.com"], available: true }),
    "/api/anilist/auth/status": () => fixtures.ANILIST_AUTH,
    "/api/anilist/accounts": () => fixtures.ANILIST_ACCOUNTS,
    // Empty shapes of requests the captured views do not show.
    "/api/media/roots": () => ({ roots: [] }),
    "/api/name_rules": () => ({ ok: true, rules: [] }),
    "/api/series_titles": () => ({ ok: true, titles: [] }),
    "/api/media_directories": () => ({ ok: true, directories: [] }),
    "/api/audio/sinks": () => ({ ok: true, available: false, sinks: [], default: null }),
    "/api/subplaylists": () => fixtures.SUBPLAYLISTS,
  };
}

function postRoute(pathname: string, body: Json): unknown {
  const strings = (key: string) =>
    Array.isArray(body[key]) ? (body[key] as unknown[]).map(String) : [];
  switch (pathname) {
    case "/api/anilist/match_batch":
      return fixtures.matchBatch(strings("sources"));
    case "/api/anilist/list_status":
      return fixtures.listStatus(Array.isArray(body.mediaIds) ? body.mediaIds.map(Number) : []);
    case "/api/media/available":
      return fixtures.mediaAvailable(strings("names"));
    case "/api/trusted_domains/check":
      return { ok: true, untrusted: [] };
    default:
      return { ok: true };
  }
}

function getRoute(routes: Record<string, () => unknown>, pathname: string): unknown {
  const route = routes[pathname];
  if (route) return route();
  const media = pathname.match(/^\/api\/anilist\/media\/(\d+)$/);
  if (media) {
    const details = fixtures.mediaDetails(Number(media[1]));
    return details ? { ok: true, media: details } : { ok: false, error: "not_found" };
  }
  return { ok: true };
}

function sendJson(res: http.ServerResponse, data: unknown): void {
  res.writeHead(200, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  res.end(JSON.stringify(data));
}

async function sendFile(res: http.ServerResponse, file: string): Promise<void> {
  const data = await readFile(file);
  const type = CONTENT_TYPES[path.extname(file).toLowerCase()] ?? "application/octet-stream";
  res.writeHead(200, { "Content-Type": type });
  res.end(data);
}

/** Like `/api/events` in `backend/konkikai/web/server.py`: topics, current values, keepalives. */
function streamEvents(req: http.IncomingMessage, res: http.ServerResponse): void {
  res.writeHead(200, {
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
  });
  const event = (name: string, data: unknown) =>
    res.write(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`);
  res.write("retry: 2000\n\n");
  event("topics", { topics: STREAM_TOPICS, stream: "mock" });
  for (const topic of STREAM_TOPICS) event(topic, TOPIC_VALUES[topic]);
  const keepalive = setInterval(() => res.write(": keepalive\n\n"), KEEPALIVE_MS);
  req.on("close", () => clearInterval(keepalive));
}

async function readBody(req: http.IncomingMessage): Promise<Json> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) chunks.push(chunk as Buffer);
  try {
    const parsed: unknown = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
    return parsed && typeof parsed === "object" ? (parsed as Json) : {};
  } catch {
    return {};
  }
}

/** Serves `dist-spa/`, falling back to `index.html` for client-side routes. */
async function serveSpa(res: http.ServerResponse, pathname: string): Promise<void> {
  const file = path.resolve(DIST, `.${decodeURIComponent(pathname)}`);
  if (file.startsWith(`${DIST}${path.sep}`)) {
    try {
      await sendFile(res, file);
      return;
    } catch {
      // Not a file of the build: an SPA route.
    }
  }
  await sendFile(res, path.join(DIST, "index.html"));
}

async function handle(
  local: boolean,
  req: http.IncomingMessage,
  res: http.ServerResponse,
): Promise<void> {
  const { pathname } = new URL(req.url ?? "/", "http://mock");
  if (pathname === "/api/events") {
    streamEvents(req, res);
    return;
  }
  if (pathname.startsWith("/thumb/")) {
    const name = path.basename(pathname);
    await sendFile(res, path.join(ASSETS, name.endsWith(".svg") ? name : "video-frame.svg"));
    return;
  }
  if (pathname.startsWith("/api/")) {
    if (req.method === "POST") {
      sendJson(res, postRoute(pathname, await readBody(req)));
    } else {
      sendJson(res, getRoute(getRoutes(local), pathname));
    }
    return;
  }
  await serveSpa(res, pathname);
}

export type MockServer = { url: string; close: () => Promise<void> };

/** Starts a mock backend on a free loopback port; `local` makes it the host UI's listener. */
export async function startMockServer(local: boolean): Promise<MockServer> {
  const server = http.createServer((req, res) => {
    handle(local, req, res).catch((err: unknown) => {
      console.error(`mock server: ${req.method} ${req.url} failed:`, err);
      if (!res.headersSent) res.writeHead(500);
      res.end();
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  return {
    url: `http://127.0.0.1:${port}/`,
    close: () =>
      new Promise<void>((resolve) => {
        // Event streams never end by themselves.
        server.closeAllConnections();
        server.close(() => resolve());
      }),
  };
}
