import type { MarkWatchedChoice } from "@/lib/player/anilist-mark";
import type { ScoreFormat } from "@/lib/player/anilist-score";
import type { AnilistTitleNames } from "@/lib/player/anilist-title-language";
import type { DownloadsPayload } from "@/lib/player/downloads";
import type { EpisodeCandidatesPayload } from "@/lib/player/episode-candidates";
import type { NotificationLogPage } from "@/lib/player/notification-log";
import type { RecentRoom } from "@/lib/player/room-address";

/**
 * Backend base URL resolution.
 *
 * VITE_KONKIKAI_API empty or unset (the normal case): same origin, which is
 * Flask itself (its loopback or LAN listener) or the Vite dev server on
 * http://127.0.0.1:5173, which proxies /api and /thumb to Flask on :5000.
 *
 * A non-empty value names Flask's HTTP origin directly, e.g.
 * VITE_KONKIKAI_API=http://127.0.0.1:5000. The backend sends no CORS headers,
 * so this only works when the page is served from that origin.
 */
const envRaw =
  typeof import.meta !== "undefined"
    ? (import.meta as ImportMeta & { env?: Record<string, string | undefined> }).env
        ?.VITE_KONKIKAI_API
    : undefined;
const envIsSet = typeof envRaw === "string";

export const API_BASE = envIsSet ? String(envRaw).replace(/\/$/, "") : "";

function resolveBase(): string {
  // Explicit non-empty env wins (Flask's HTTP origin).
  if (envIsSet && API_BASE) {
    return API_BASE;
  }

  // Empty env or unset: same origin, Flask itself or the Vite proxy in dev.
  if (typeof window !== "undefined" && window.location?.origin) {
    return window.location.origin;
  }

  return "http://127.0.0.1:5000";
}

const BROWSER_ID_KEY = "konkikai-browser-id";
const CLIENT_DEVICE_KEY = "konkikai-client-device";

function generateId(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `c-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

function getOrCreateClientId(): string {
  if (typeof window === "undefined" || !window.localStorage) {
    return "ssr";
  }
  try {
    let id = localStorage.getItem(BROWSER_ID_KEY);
    if (!id) {
      id = generateId();
      localStorage.setItem(BROWSER_ID_KEY, id);
    }
    return id;
  } catch {
    return "anon";
  }
}

// Per page load and not in `sessionStorage`: a reload must get a new ID,
// and "Duplicate tab" copies `sessionStorage`.
const tabId = generateId();

export function getTabId(): string {
  return tabId;
}

/**
 * Parse a display label from the User-Agent. Prefer this over navigator.platform
 * (Android Firefox reports platform as "Linux armv81", which is useless).
 */
function labelFromUserAgent(ua: string): string {
  const raw = ua || "";
  const u = raw.toLowerCase();
  let device: string | undefined;

  // Firefox Android: "Android 14; Mobile; rv:…" — no model
  let m = raw.match(/Android\s+([\d.]+);\s*Mobile\b/i);
  if (m) {
    device = `Android ${m[1]}`;
  } else {
    // Chrome/Samsung: "Android 14; Pixel 8 Build/…" or "SM-S911B"
    m = raw.match(/Android\s+([\d.]+);\s*([^;)]+?)(?:\s+Build\/|;|\))/i);
    if (m) {
      const model = m[2].replace(/\s+/g, " ").trim();
      if (model && !/^(K|wv|Linux|Mobile)$/i.test(model)) {
        device = `${model} - Android ${m[1]}`;
      } else {
        device = `Android ${m[1]}`;
      }
    }
  }

  if (!device && /iphone/i.test(raw)) {
    m = raw.match(/iPhone OS (\d+)[._](\d+)/i);
    device = m ? `iPhone - iOS ${m[1]}.${m[2]}` : "iPhone";
  } else if (!device && /ipad/i.test(raw)) {
    m = raw.match(/CPU OS (\d+)[._](\d+)/i);
    device = m ? `iPad - iPadOS ${m[1]}.${m[2]}` : "iPad";
  } else if (!device && /windows/i.test(u)) {
    device = "Windows";
  } else if (!device && /mac os x|macintosh/i.test(u)) {
    device = "macOS";
  } else if (!device && /cros/i.test(u)) {
    device = "ChromeOS";
  } else if (!device && /linux/i.test(u) && !/android/i.test(u)) {
    device = "Linux";
  }

  let browser: string | undefined;
  if (/firefox|fxios/i.test(u)) browser = "Firefox";
  else if (/edg\/|edgios|edga/i.test(u)) browser = "Edge";
  else if (/crios/i.test(u)) browser = "Chrome";
  else if (/chrome/i.test(u) && !/chromium|edg/i.test(u)) browser = "Chrome";
  else if (/chromium/i.test(u)) browser = "Chromium";
  else if (/safari/i.test(u) && !/chrome|chromium/i.test(u)) browser = "Safari";

  return [device, browser].filter(Boolean).join(" - ") || "unknown client";
}

/** Best-effort device label for X-Client-Device (UA parse + optional Client Hints). */
export function refreshClientDeviceHint(): void {
  if (typeof window === "undefined" || !window.sessionStorage) return;
  try {
    // Always start from UA — works on Firefox Android (no userAgentData).
    const label = labelFromUserAgent(navigator.userAgent || "");
    sessionStorage.setItem(CLIENT_DEVICE_KEY, label);

    const uaData = (
      navigator as Navigator & {
        userAgentData?: {
          mobile?: boolean;
          platform?: string;
          getHighEntropyValues?: (hints: string[]) => Promise<Record<string, string>>;
        };
      }
    ).userAgentData;
    if (!uaData?.getHighEntropyValues) return;

    void uaData
      .getHighEntropyValues(["model", "platform", "platformVersion"])
      .then((v) => {
        const model =
          typeof v.model === "string" && v.model.trim() && v.model !== "Unknown"
            ? v.model.trim()
            : "";
        const platform = typeof v.platform === "string" ? v.platform.trim() : "";
        const ver = typeof v.platformVersion === "string" ? v.platformVersion.trim() : "";
        // Prefer model + Android version when Client Hints are richer than UA.
        if (model || (platform && ver)) {
          const os = platform && ver ? `${platform} ${ver.split(".")[0]}` : platform || undefined;
          const parts = [model || undefined, os].filter(Boolean);
          let browser: string | undefined;
          const u = (navigator.userAgent || "").toLowerCase();
          if (u.includes("firefox")) browser = "Firefox";
          else if (u.includes("edg")) browser = "Edge";
          else if (u.includes("chrome")) browser = "Chrome";
          else if (u.includes("safari")) browser = "Safari";
          if (browser) parts.push(browser);
          if (parts.length) {
            sessionStorage.setItem(CLIENT_DEVICE_KEY, parts.join(" - "));
          }
        }
      })
      .catch(() => {
        /* keep UA label */
      });
  } catch {
    /* ignore */
  }
}

/**
 * What the backend read from a file name, after the file name rules,
 * ready to show (`displays` of the playlist payload); `null` when the parse has nothing to show.
 * `kind` names a special episode, the OVA, OAD or ONA type,
 * or the tag of a regular episode.
 * A link to a video site is not parsed: its title is the looked-up one or a placeholder.
 */
export type ParseDisplay = {
  title: string | null;
  episode: number | null;
  episodeTitle: string | null;
  year: number | null;
  kind: string | null;
  /** The file name that was read; set for links other than to video sites only. */
  fileName?: string;
  /** Set for links to video sites only. */
  videoLink?: boolean;
  /** False while the title of a video link is a placeholder. */
  titleResolved?: boolean;
  /** Channel name of a video link, null when unknown. */
  channel?: string | null;
};

type ClientIdentity = {
  clientId?: string;
  tabId?: string;
  device?: string;
  pageHost?: string;
};

function clientIdentity(): ClientIdentity {
  if (typeof window === "undefined") return {};
  const identity: ClientIdentity = {
    clientId: getOrCreateClientId(),
    tabId: getTabId(),
  };
  try {
    identity.device = sessionStorage.getItem(CLIENT_DEVICE_KEY) || undefined;
  } catch {
    /* ignore */
  }
  // Page host as seen by the browser (LAN IP / hostname user typed).
  try {
    identity.pageHost = window.location?.host || undefined;
  } catch {
    /* ignore */
  }
  return identity;
}

function clientIdentityHeaders(): Record<string, string> {
  const { clientId, tabId, device, pageHost } = clientIdentity();
  const headers: Record<string, string> = {};
  if (clientId) headers["X-Client-Id"] = clientId;
  if (tabId) headers["X-Tab-Id"] = tabId;
  if (device) headers["X-Client-Device"] = device;
  if (pageHost) headers["X-Client-Page-Host"] = pageHost;
  return headers;
}

export type AnilistSyncState = {
  enabled: boolean;
  forced: boolean;
  heldHere: boolean;
  offEpoch: number;
  holders: string[];
};

export type AnilistNotice = {
  reason: "expired" | "revoked" | "removed";
  username: string;
};

export type AnilistAccount = {
  userId: number;
  username: string;
  avatar?: string | null;
  host: boolean;
  enabled: boolean;
  forced: boolean;
  /** True when this host page's browser id still holds a token for the account. */
  here?: boolean;
  devices: {
    label: string;
    local: boolean;
    holding: boolean;
    here?: boolean;
  }[];
};

function url(path: string, query?: Record<string, string | number | undefined>): string {
  const base = resolveBase();
  const u = new URL(
    path.startsWith("/") ? path : `/${path}`,
    base.endsWith("/") ? base : `${base}/`,
  );
  if (query) {
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== "") u.searchParams.set(k, String(v));
    }
  }
  return u.toString();
}

/** For `navigator.sendBeacon` on page unload, which cannot send headers. */
export function anilistReleaseUrl(): string {
  const { clientId, tabId } = clientIdentity();
  return url("/api/anilist/sync/release", { client_id: clientId, tab_id: tabId });
}

/** `EventSource` cannot send headers, so the identity goes into the query. */
export function eventsUrl(): string {
  const { clientId, device, pageHost } = clientIdentity();
  return url("/api/events", { client_id: clientId, device, page_host: pageHost });
}

async function getJson<T>(
  path: string,
  query?: Record<string, string | number | undefined>,
): Promise<T> {
  const res = await fetch(url(path, query), {
    headers: { Accept: "application/json", ...clientIdentityHeaders() },
  });
  if (!res.ok) throw new Error(`${res.status} ${path}`);
  return res.json() as Promise<T>;
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(url(path), {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...clientIdentityHeaders(),
    },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${res.status} ${path}`);
  return res.json() as Promise<T>;
}

export type AnilistSearchCard = {
  id: number;
  title: string | null;
  coverImage: string | null;
  format: string | null;
  episodes: number | null;
  seasonYear: number | null;
  synopsis: string;
  siteUrl: string;
};

export type AnilistMediaTitle = {
  romaji: string | null;
  english: string | null;
  native: string | null;
  userPreferred: string | null;
};

/** `/api/anilist/media/<id>`: AniList details of one media, cached by the backend for all clients. */
export type AnilistMediaDetails = {
  id: number;
  siteUrl: string;
  title: AnilistMediaTitle;
  /** `coverImage.extraLarge`, else `large`, else `medium`. */
  keyVisual: string | null;
  color: string | null;
  format: string | null;
  status: string | null;
  episodes: number | null;
  duration: number | null;
  season: string | null;
  seasonYear: number | null;
  averageScore: number | null;
  genres: string[];
  synonyms: string[];
  studios: string[];
  /** `airingAt` in epoch seconds. */
  nextAiring: { episode: number; airingAt: number } | null;
  /** Plain text with paragraph breaks; "" when there is none. */
  synopsis: string;
};

/** Failures come with HTTP 200, so that `rateLimitedFor` reaches the caller. */
export type AnilistMediaDetailsResult =
  | { ok: true; media: AnilistMediaDetails }
  | { ok: false; error: string; rateLimited?: boolean; rateLimitedFor?: number };

export type AnilistMappingEntry = {
  id: number;
  mode: "manual";
  title: string | null;
  url: string | null;
  coverImage: string | null;
  episodes: number | null;
};

/** Mapping writes report failures in the body, which the dialog shows itself. */
export type AnilistMappingWriteResult = {
  ok: boolean;
  key?: string;
  error?: string;
  mapping?: AnilistMappingEntry;
  cleared?: boolean;
  rateLimitedFor?: number;
};

/** The toast of an AniList progress write, as the backend also queues it for other browsers. */
export type AnilistProgressToast = {
  kind: "anilist_progress";
  message: string;
  title: string;
  episode: number;
  coverImage: string | null;
  mediaId: number;
  status: string;
  completed: boolean;
  needsScore: boolean;
};

export type AnilistMarkWatchedResult =
  | ({ ok: true; updated: true; toast: AnilistProgressToast } & AnilistProgressToast)
  | {
      ok: false;
      error: "choice_required";
      mediaId: number;
      episode: number;
      progress: number;
      status: string | null;
      /** Empty when the choice sent no longer applies. */
      choices: MarkWatchedChoice[];
    }
  | { ok: false; error: "episode_beyond_total"; total: number }
  | { ok: false; error: "list_unavailable"; rateLimited: boolean }
  /** `rateLimited` is false when AniList is unavailable for another reason. */
  | { ok: false; error: "match_unavailable"; rateLimited: boolean }
  | { ok: false; error: "no_anilist_match" | "no_episode" }
  /** A source together with `mediaId`/`episode`, or an empty or over-long source. */
  | { ok: false; error: "bad_request" }
  | {
      ok: false;
      error: "not_logged_in" | "bad_mediaId" | "bad_episode" | "bad_choice" | "update_failed";
    };

export type AnilistScoreResult =
  | { ok: true; mediaId: number; scoreFormat: string; score: number }
  | { ok: false; error: "bad_mediaId" | "not_logged_in" | "login_expired" | "list_unavailable" };

export type AnilistScoreSaveResult =
  | {
      ok: true;
      mediaId: number;
      score: number;
      scoreFormat: string;
      status: string | null;
    }
  | { ok: false; error: "score_format_changed"; scoreFormat: string }
  | {
      ok: false;
      error:
        | "bad_mediaId"
        | "bad_score"
        | "bad_scoreFormat"
        | "not_logged_in"
        | "login_expired"
        | "update_failed";
    };

/** Like `getJson`, but a 4xx/5xx response with a JSON body is returned, not thrown. */
async function getJsonResult<T>(
  path: string,
  query?: Record<string, string | number | undefined>,
): Promise<T> {
  const res = await fetch(url(path, query), {
    headers: { Accept: "application/json", ...clientIdentityHeaders() },
  });
  return res.json() as Promise<T>;
}

/** Like `postJson`, but a 4xx/5xx response with a JSON body is returned, not thrown. */
async function postJsonResult<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(url(path), {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...clientIdentityHeaders(),
    },
    body: JSON.stringify(body),
  });
  return res.json() as Promise<T>;
}

/** Syncplay's `onlySwitchToTrustedDomains` and `trustedDomains`. */
export type TrustedDomains = { only_trusted: boolean; domains: string[] };

/** The lookup of link titles; `available` says whether the host has yt-dlp. */
export type LinkTitles = { enabled: boolean; hosts: string[]; available: boolean };

export type SaveResult<T> = ({ ok: true } & T) | { ok: false; error: string };

/** Like `postJson`, but every failure is returned as `{ ok: false, error }`, never thrown. */
async function postSave<T>(path: string, body: unknown): Promise<SaveResult<T>> {
  let res: Response;
  try {
    res = await fetch(url(path), {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        ...clientIdentityHeaders(),
      },
      body: JSON.stringify(body),
    });
  } catch {
    return { ok: false, error: "Server not reachable" };
  }
  const data = (await res.json().catch(() => undefined)) as
    ({ ok?: boolean; error?: string } & T) | undefined;
  if (!res.ok) return { ok: false, error: data?.error || `${res.status} ${res.statusText}` };
  if (!data || data.ok === false) return { ok: false, error: data?.error || "Save failed" };
  return { ...data, ok: true };
}

/** Answer of `POST /api/syncplay_playlist` with ops. */
export type PlaylistOpsResult = {
  message?: string;
  error?: string;
  playlist?: string[];
  /** Every sub-playlist the request wrote, by id. */
  lists?: Record<string, string[]>;
  /** For `remove_everywhere`: the removed entries, indices before the removal. */
  removed?: { list: string; index: number; path: string }[];
};

/** Body of `POST /api/subplaylists`. */
export type SubplaylistAction =
  | { action: "create"; name: string }
  | { action: "rename"; id: string; name: string }
  | { action: "reorder"; ids: string[] }
  | { action: "delete"; id: string }
  | { action: "restore"; id: string; name: string; index: number; playlist: string[] }
  | { action: "clear_played"; id: string }
  | { action: "played_rule"; position_percent: number; played_percent: number };

/** Answer of `POST /api/subplaylists`; the fields besides `ok` depend on the action. */
export type SubplaylistActionResult =
  | {
      ok: true;
      /** `create` */
      id?: string;
      /** `delete` */
      name?: string;
      index?: number;
      playlist?: string[];
      /** `clear_played` */
      removed?: number;
    }
  | { ok: false; error: string };

export type AppSettings = {
  ftpHost?: string;
  ftpUser?: string;
  ftpDownloadDir?: string;
  searchScript?: string;
  ftpIndexRoot?: string;
  maxConcurrentDownloads?: string;
  downloadSpeedLimit?: string;
  mpvPath?: string;
  mpvArgs?: string;
  anilistSync?: string;
  anilistPositionPercent?: string;
  anilistPlayedPercent?: string;
};

/** Combined /api/status payload (status + metadata + volume). */
export type PlayerStatus = {
  /** False while mpv is unavailable; the payload then carries nothing else. */
  available?: boolean;
  result?: string | null;
  title?: string;
  artist?: string;
  length?: number;
  position?: number;
  volume?: number | null;
  muted?: boolean;
  thumbnail?: string | null;
};

/** The most sources one `POST /api/anilist/match_batch` accepts (the backend's `MATCH_BATCH_MAX`). */
const ANILIST_MATCH_BATCH_MAX = 1000;

type AnilistMatchBatch = {
  ok?: boolean;
  results: Record<
    string,
    {
      matched: boolean;
      id?: number | null;
      title?: string | null;
      names?: AnilistTitleNames;
      mode?: string;
      url?: string | null;
      coverImage?: string | null;
      rateLimited?: boolean;
      rateLimitedFor?: number;
      episode: number | null;
      /** The series match and episode after anime-relations; null without both. */
      target: { mediaId: number; episode: number; coverImage?: string | null } | null;
    }
  >;
  rateLimited?: boolean;
  rateLimitedFor?: number;
  /** Seconds after which deferred sources are worth requesting again. */
  retryAfter?: number | null;
};

export const konkikaiApi = {
  get base() {
    return resolveBase();
  },

  capabilities: () =>
    getJson<{
      ok: boolean;
      local: boolean;
      /** True only on the loopback host; gates system-browser opens. */
      can_open_url?: boolean;
      /** Python's `sys.platform` of the host, such as "linux" or "win32". */
      platform?: string;
      lan?: { running: boolean; port: number };
      loopback_port?: number;
    }>("/api/capabilities"),

  lanStatus: () =>
    getJson<{
      ok: boolean;
      running?: boolean;
      port?: number;
      /** The host's LAN addresses, most likely one first; only sent to the host while running. */
      addresses?: string[];
    }>("/api/lan"),

  setLan: (enabled: boolean) =>
    postJson<{ ok: boolean; running?: boolean; error?: string }>("/api/lan", {
      enabled,
    }),

  nameRules: () => getJson<{ ok: boolean; rules: string[]; error?: string }>("/api/name_rules"),
  setNameRules: (rules: string[]) =>
    postSave<{ rules: string[] }>("/api/name_rules", { rules }),
  seriesTitles: () => getJson<{ ok: boolean; titles: string[] }>("/api/series_titles"),
  setSeriesTitles: (titles: string[]) =>
    postSave<{ titles: string[] }>("/api/series_titles", { titles }),
  /** Open to LAN clients; `added` is false when the title is already in the list. */
  addSeriesTitle: (title: string) =>
    postSave<{ titles: string[]; added: boolean }>("/api/series_titles/add", { title }),
  linkTitles: () => getJson<{ ok: boolean } & LinkTitles>("/api/link_titles"),
  setLinkTitles: (body: Partial<Pick<LinkTitles, "enabled" | "hosts">>) =>
    postSave<LinkTitles>("/api/link_titles", body),
  mediaDirectories: () =>
    getJson<{ ok: boolean; directories: string[]; path?: string }>("/api/media_directories"),

  setMediaDirectories: (directories: string[]) =>
    postSave<{ directories: string[] }>("/api/media_directories", { directories }),

  syncplayRoom: () =>
    getJson<{
      ok: boolean;
      room: string;
      name?: string;
      connected?: boolean;
      server?: string;
    }>("/api/syncplay_room"),

  syncplayRecentRooms: () =>
    getJson<{ ok?: boolean; rooms?: RecentRoom[] }>("/api/syncplay_recent_rooms"),
  setSyncplayRecentRooms: (rooms: RecentRoom[]) =>
    postSave<{ rooms: RecentRoom[] }>("/api/syncplay_recent_rooms", { rooms }),
  appSettings: () => getJson<{ ok?: boolean } & AppSettings>("/api/settings"),
  setAppSettings: (body: AppSettings) =>
    postSave<AppSettings>("/api/settings", body),
  /** Host only. Tells whether a password is saved, never the password itself. */
  ftpPassword: () => getJson<{ ok?: boolean; saved?: boolean }>("/api/ftp/password"),
  /** `""` removes the saved password. */
  setFtpPassword: (password: string) =>
    postSave<{ saved: boolean }>("/api/ftp/password", { password }),
  trustedDomains: () => getJson<{ ok?: boolean } & TrustedDomains>("/api/trusted_domains"),
  setTrustedDomains: (body: TrustedDomains) =>
    postSave<TrustedDomains>("/api/trusted_domains", body),
  /** The URLs among `urls` that the backend only opens when picked here. */
  untrustedUrls: (urls: string[]) =>
    postJson<{ ok?: boolean; untrusted?: string[] }>("/api/trusted_domains/check", { urls }),
  setSyncplayRoom: (room: string, server?: string) =>
    postSave<{ room: string; connected: boolean; server?: string }>(
      "/api/syncplay_room",
      server === undefined ? { room } : { room, server },
    ),

  syncplayName: () =>
    getJson<{ ok: boolean; name?: string; configured?: string }>("/api/syncplay_name"),
  setSyncplayName: (name: string) =>
    postSave<{ name: string }>("/api/syncplay_name", { name }),

  syncplayImportStatus: () =>
    getJson<{ ok: boolean; path?: string; available?: boolean; configured?: boolean }>(
      "/api/import_syncplay",
    ),
  /** Merge Syncplay's settings from syncplay.ini into config.toml. */
  importSyncplay: () =>
    postJsonResult<{
      ok: boolean;
      error?: string;
      path?: string;
      from?: string;
      imported?: string[];
      name?: string;
      room?: string;
      server?: string;
    }>("/api/import_syncplay", {}),

  room: () =>
    getJson<{
      ok: boolean;
      room?: string;
      self_name?: string;
      users: Array<{
        name: string;
        file?: string | null;
        file_size?: number | null;
        /** Length of the user's file in seconds, when known. */
        file_duration?: number | null;
        /** False when the file is not the current shared playlist item. */
        file_matches?: boolean | null;
        /** False when the size differs from that of our own file of the same name. */
        size_matches?: boolean | null;
        /** False when the length differs from that of our own file of the same name. */
        duration_matches?: boolean | null;
        position?: number | null;
        paused?: boolean | null;
        ready?: boolean | null;
        is_self?: boolean;
      }>;
      /** Message of the day from the Syncplay server, absent when it sent none. */
      motd?: string | null;
      /** Who paused playback last in this room; `at` is in epoch seconds. */
      last_pause?: { by: string; position: number; at: number } | null;
      connected?: boolean;
      server?: string;
    }>("/api/room"),

  /** The latest `limit` lines of the room log, oldest first. */
  roomLog: (limit: number) =>
    getJson<{ ok: boolean; log: string[] }>("/api/room/log", { limit }),

  /** Room playhead and our reply of the latest Syncplay ping. */
  roomSync: () =>
    getJson<{
      ok: boolean;
      room_position?: number;
      room_paused?: boolean;
      set_by?: string | null;
      position?: number;
      paused?: boolean;
      rtt?: number;
      /** Seconds since the ping, when the backend answered. */
      age_s?: number;
    }>("/api/room/sync"),

  /** Notification log entries after the cursor; without one, only the newest `seq`. */
  notifications: (after?: number) => getJson<NotificationLogPage>("/api/notifications", { after }),

  status: () => getJson<PlayerStatus>("/api/status"),

  setVolume: (level: number) =>
    getJson<{ result: string }>(`/api/volume/${Math.min(1, Math.max(0, level)).toFixed(2)}`),

  setMute: (muted: boolean) =>
    getJson<{ result: string; muted: boolean }>(`/api/mute/${muted ? 1 : 0}`),

  play: () => getJson<{ result: unknown }>("/api/play"),
  pause: () => getJson<{ result: unknown }>("/api/pause"),
  playPause: () => getJson<{ result: unknown }>("/api/play-pause"),

  seek: (seconds: number) => getJson<{ result: string }>(`/api/seek/${Math.trunc(seconds)}`),

  seekAbsolute: (position: number) =>
    getJson<{ result: string }>(`/api/seek_absolute/${Math.max(0, Math.floor(position))}`),

  syncplayPlaylist: () =>
    getJson<{ playlist: string[]; displays?: Record<string, ParseDisplay | null> }>(
      "/api/syncplay_playlist",
    ),

  syncplayCurrent: () =>
    getJson<{ current_item: string | null }>("/api/syncplay_current"),

  setSyncplayPlaylist: (playlist: string[]) =>
    postJson<{ message?: string; error?: string; playlist?: string[] }>("/api/syncplay_playlist", {
      playlist,
    }),

  /** Race-safe playlist mutation — server applies ops to its current list. */
  applySyncplayPlaylistOps: (ops: Array<Record<string, unknown>>) =>
    postJson<PlaylistOpsResult>("/api/syncplay_playlist", { ops }),

  /** Like `applySyncplayPlaylistOps`, but an error answer (e.g. `unknown_list`) is returned, not thrown. */
  applyPlaylistOpsResult: (ops: Array<Record<string, unknown>>) =>
    postJsonResult<PlaylistOpsResult>("/api/syncplay_playlist", { ops }),

  /** The sub-playlists snapshot, see `parseSubplaylistsSnapshot`. */
  subplaylists: () => getJson<unknown>("/api/subplaylists"),

  subplaylistAction: (body: SubplaylistAction) =>
    postJsonResult<SubplaylistActionResult>("/api/subplaylists", body),

  setSyncplayIndex: (index: number) =>
    postJson<{ message?: string; error?: string }>("/api/syncplay_set_index", { index }),

  thumbUrl(path: string | undefined | null): string | undefined {
    if (path == null) return undefined;
    const trimmed = String(path).trim();
    if (!trimmed || trimmed === "None" || trimmed === "null") return undefined;

    if (/^https?:\/\//i.test(trimmed)) {
      try {
        const u = new URL(trimmed);
        // Flask is HTTP-only: never leave https:// on :5000
        if (u.port === "5000" || u.port === "") {
          u.protocol = "http:";
        }
        // Prefer same-origin so Vite can proxy /thumb (and phone never hits :5000)
        if (
          typeof window !== "undefined" &&
          (u.port === "5000" || u.pathname.startsWith("/thumb"))
        ) {
          return `${window.location.origin}${u.pathname}${u.search}`;
        }
        return u.toString();
      } catch {
        return trimmed;
      }
    }

    const withSlash = trimmed.startsWith("/") ? trimmed : `/${trimmed}`;
    return `${resolveBase()}${withSlash}`;
  },

  pendingThumb(): string {
    return `${resolveBase()}/thumb/_pending.webp`;
  },

  /** Absolute roots the server is allowed to list (Syncplay media dirs). */
  mediaRoots: () => getJson<{ roots: string[] }>("/api/media/roots"),

  /**
   * List one directory under a media root.
   * `path` is relative to that root ("" = root). Server must refuse path escape.
   */
  mediaList: (root: number, path = "") =>
    getJson<{ path: string; entries: MediaListEntry[] }>("/api/media/list", {
      root,
      path,
    }),

  /** Ask the backend to rescan the media index. */
  mediaRescan: (opts?: { force?: boolean; reason?: string }) =>
    postJson<{ ok?: boolean; running?: boolean; started?: boolean }>("/api/media/rescan", {
      force: !!opts?.force,
      reason: opts?.reason || "ui",
    }),
  mediaAvailable: (names: string[]) =>
    postJson<{ available: Record<string, boolean>; partial?: Record<string, boolean> }>(
      "/api/media/available",
      {
        names,
      },
    ),
  /** Substring search across all media roots (files only, basename match). */
  mediaSearch: (q: string) =>
    getJson<{
      q: string;
      results: MediaSearchHit[];
      count: number;
      truncated?: boolean;
    }>("/api/media/search", { q }),

  /**
   * List one FTP directory (browse only, non-recursive).
   * The backend caches listings; `refresh` discards that whole cache first.
   */
  ftpList: (path = "/", refresh = false) =>
    getJson<{
      ok: boolean;
      path?: string;
      entries: MediaListEntry[];
      truncated?: boolean;
      cached?: boolean;
      message?: string;
      error?: string;
    }>("/api/ftp/list", refresh ? { path, refresh: 1 } : { path }),

  /** FTP catalog search (the search script, else konkikai's index of the server). Soft-fails when offline. */
  ftpSearch: (q: string) =>
    getJson<{
      ok: boolean;
      results: FtpSearchHit[];
      count?: number;
      truncated?: boolean;
      message?: string;
      error?: string;
      warnings?: string[];
    }>("/api/ftp/search", { q }),

  /** Queue a background FTP download into FTP_DOWNLOAD_DIR (netrc auth). */
  ftpDownload: (path: string) =>
    postJson<{
      ok: boolean;
      status?: string;
      name?: string;
      local_path?: string;
      message?: string;
      error?: string;
    }>("/api/ftp/download", { path }),

  ftpDownloads: () => getJson<DownloadsPayload>("/api/ftp/downloads"),
  ftpCancelDownload: (path: string) =>
    postJsonResult<
      { ok: true; status: "removed" | "aborting" | "aborted" } | { ok: false; error: string }
    >("/api/ftp/download/cancel", { path }),
  ftpPauseDownload: (path: string) =>
    postJsonResult<{ ok: true; status: "paused" | "pausing" } | { ok: false; error: string }>(
      "/api/ftp/download/pause",
      { path },
    ),
  ftpResumeDownload: (path: string) =>
    postJsonResult<{ ok: true; status: "queued" } | { ok: false; error: string }>(
      "/api/ftp/download/resume",
      { path },
    ),
  ftpMoveDownload: (path: string, index: number) =>
    postJsonResult<{ ok: true; index: number } | { ok: false; error: string }>(
      "/api/ftp/download/move",
      { path, index },
    ),
  ftpClearDownloads: () =>
    postJson<{ ok: boolean; removed: number }>("/api/ftp/downloads/clear", {}),
  /** `status` is the download's state when the backend reports one. */
  ftpResumePartial: (name: string) =>
    postJsonResult<
      | { ok: true; status?: "queued" | "downloading" | "paused" }
      | { ok: false; error: "not_partial" | "outside_download_dir" | "remote_unknown" | string }
    >("/api/ftp/partial/resume", { name }),

  /** pactl sinks of the host (Settings, Audio output). */
  audioSinks: () =>
    getJson<{
      ok?: boolean;
      available: boolean;
      sinks: Array<{
        name: string;
        description: string;
        volume: number;
        muted: boolean;
        default: boolean;
      }>;
      default: string | null;
      message?: string;
    }>("/api/audio/sinks"),

  setAudioDefaultSink: (name: string, moveStreams = true) =>
    postJson<{
      ok?: boolean;
      default?: string;
      moved?: number;
      sinks?: Array<{
        name: string;
        description: string;
        volume: number;
        muted: boolean;
        default: boolean;
      }>;
      error?: string;
    }>("/api/audio/default_sink", { name, move_streams: moveStreams }),

  setAudioSinkVolume: (name: string, volume: number, muted?: boolean) =>
    postJson<{
      ok?: boolean;
      name?: string;
      volume?: number;
      muted?: boolean;
      error?: string;
    }>("/api/audio/sink_volume", {
      name,
      volume,
      ...(muted !== undefined ? { muted } : {}),
    }),

  setAudioSinkMute: (name: string, muted: boolean) =>
    postJson<{ ok?: boolean; name?: string; muted?: boolean; error?: string }>(
      "/api/audio/sink_mute",
      { name, muted },
    ),

  anilistAuthStatus: () =>
    getJson<{
      ok?: boolean;
      loggedIn: boolean;
      configured?: boolean;
      username?: string | null;
      userId?: number | null;
      avatar?: string | null;
      sync: AnilistSyncState | null;
      /** False while `anilist.sync` in the host's `config.toml` stops updates for every account. */
      watchEnabled?: boolean;
      notice: AnilistNotice | null;
    }>("/api/anilist/auth/status"),

  anilistLoginWithToken: (accessToken: string) =>
    postJson<{
      ok?: boolean;
      loggedIn?: boolean;
      username?: string;
      userId?: number;
      avatar?: string | null;
      error?: string;
    }>("/api/anilist/auth/login", { accessToken }),

  anilistSetSync: (enabled: boolean) =>
    postJson<{ ok?: boolean; sync?: AnilistSyncState; error?: string }>("/api/anilist/sync", {
      enabled,
    }),

  anilistAccounts: () =>
    getJson<{ ok?: boolean; accounts?: AnilistAccount[] }>("/api/anilist/accounts"),

  anilistAccountSync: (userId: number, enabled: boolean) =>
    postJson<{ ok?: boolean; sync?: AnilistSyncState; error?: string }>(
      `/api/anilist/accounts/${userId}/sync`,
      { enabled },
    ),

  anilistAccountRemove: (userId: number) =>
    postJson<{ ok?: boolean; error?: string }>(`/api/anilist/accounts/${userId}/remove`, {}),

  anilistLogout: () => postJson<{ ok?: boolean }>("/api/anilist/auth/logout", {}),

  /** The show's current score in the account's score format, refreshed from AniList. */
  anilistScoreGet: (mediaId: number) =>
    getJsonResult<AnilistScoreResult>("/api/anilist/score", { mediaId }),
  /** Saves a native score of `scoreFormat`; 0 removes the score. */
  anilistScore: (mediaId: number, score: number, scoreFormat: ScoreFormat) =>
    postJsonResult<AnilistScoreSaveResult>("/api/anilist/score", {
      mediaId,
      score,
      scoreFormat,
    }),

  /** Series match, backend-parsed episode and progress target of playlist sources. */
  /** Asks in batches of the backend's `MATCH_BATCH_MAX` sources and merges the answers. */
  anilistMatchBatch: async (sources: string[]): Promise<AnilistMatchBatch> => {
    const answers: AnilistMatchBatch[] = [];
    for (let i = 0; i < sources.length || i === 0; i += ANILIST_MATCH_BATCH_MAX) {
      answers.push(
        await postJson<AnilistMatchBatch>("/api/anilist/match_batch", {
          sources: sources.slice(i, i + ANILIST_MATCH_BATCH_MAX),
        }),
      );
    }
    if (answers.length === 1) return answers[0]!;
    const retryAfters = answers.flatMap((a) => (typeof a.retryAfter === "number" ? [a.retryAfter] : []));
    return {
      ...answers.at(-1)!,
      results: Object.assign({}, ...answers.map((a) => a.results)),
      rateLimited: answers.some((a) => a.rateLimited),
      retryAfter: retryAfters.length ? Math.max(...retryAfters) : null,
    };
  },

  anilistMediaProgress: (username: string, mediaId: number) =>
    getJson<{
      ok: boolean;
      progress?: number;
      source?: string;
      error?: string;
    }>("/api/anilist/media_progress", { username, id: mediaId }),

  anilistSearch: (params: { q: string; page?: number } | { id: number }) =>
    getJson<{
      ok: boolean;
      page?: number;
      hasNextPage?: boolean;
      error?: "rate_limited" | "unavailable";
      rateLimited?: boolean;
      rateLimitedFor?: number;
      results: AnilistSearchCard[];
    }>("/api/anilist/search", params),
  anilistMediaDetails: (id: number) =>
    getJson<AnilistMediaDetailsResult>(`/api/anilist/media/${id}`),
  anilistMapping: (source: string) =>
    getJson<{
      ok: boolean;
      key: string;
      mapping: AnilistMappingEntry | null;
      /**
       * Set for a link to a video site, whose mapping applies to the series on this channel,
       * or to this video only when `channel` is null.
       */
      link: { channel: string | null } | null;
      current: {
        matched: boolean;
        id?: number | null;
        title?: string | null;
        mode?: string;
        url?: string | null;
        coverImage?: string | null;
        rateLimited?: boolean;
        rateLimitedFor?: number;
      };
    }>("/api/anilist/mapping", { source }),
  anilistSetMapping: (source: string, mediaId: number) =>
    postJsonResult<AnilistMappingWriteResult>("/api/anilist/mapping", { source, mediaId }),
  /** Permanent “not anime / no AniList entry” mapping (wins over automatic match). */
  anilistUnmatch: (source: string) =>
    postJsonResult<AnilistMappingWriteResult>("/api/anilist/mapping", { source, mediaId: null }),
  anilistClearMapping: (source: string) =>
    postJsonResult<AnilistMappingWriteResult>("/api/anilist/mapping/clear", { source }),
  anilistMarkWatched: (mediaId: number, episode: number, choice?: MarkWatchedChoice) =>
    postJsonResult<AnilistMarkWatchedResult>("/api/anilist/mark_watched", {
      mediaId,
      episode,
      choice,
    }),
  /** Marks a playlist row's episode watched; the backend resolves its show and episode. */
  anilistMarkSourceWatched: (source: string, choice?: MarkWatchedChoice) =>
    postJsonResult<AnilistMarkWatchedResult>("/api/anilist/mark_watched", { source, choice }),

  /** MediaList progress/status/score for many media ids (requires login). */
  anilistListStatus: (mediaIds: number[], opts?: { bypassCache?: boolean }) =>
    postJson<{
      ok?: boolean;
      results: Record<
        string,
        {
          inList: boolean;
          progress: number | null;
          status: string | null;
          /** In `scoreFormat`; 0 when unscored, null when not on the list. */
          score: number | null;
          episodes?: number | null;
        }
      >;
      scoreFormat: string;
      rateLimited?: boolean;
      rateLimitedFor?: number;
      /** Seconds until list status is worth requesting again; set only when some ids lack one. */
      retryAfter?: number | null;
      error?: string;
    }>("/api/anilist/list_status", {
      mediaIds,
      bypassCache: opts?.bypassCache ?? false,
    }),

  /** Clear this user's MediaList + reported-episode caches on the server. */
  anilistCacheFlush: () =>
    postJson<{
      ok?: boolean;
      clearedListEntries?: number;
      clearedReported?: number;
      ingestedEntries?: number;
      ingestedMedia?: number;
      catalogMedia?: number;
      catalogTitleMap?: number;
      error?: string;
    }>("/api/anilist/cache/flush", {}),

  /** Local and remote files matching the episode of a playlist entry's file name. */
  episodeCandidates: (name: string) =>
    getJson<EpisodeCandidatesPayload>("/api/media/episode-candidates", {
      name,
    }),

  /** Next episode files for every CURRENT (watching) show; optional SFTP filename fill-in. */
  anilistWatchingNext: async (body: {
    username: string;
    count: number;
    includeFtp?: boolean;
    extraUsernames?: string[];
  }) => {
    const res = await fetch(url("/api/anilist/watching_next"), {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        ...clientIdentityHeaders(),
      },
      body: JSON.stringify({
        username: body.username,
        count: body.count,
        includeFtp: body.includeFtp ?? false,
        extraUsernames: body.extraUsernames ?? [],
      }),
    });
    return (await res.json()) as {
      ok: boolean;
      added?: Array<{
        path: string;
        name?: string;
        episode?: number;
        title?: string;
        mediaId?: number;
        source?: string;
        remote?: string;
      }>;
      shows?: Array<{
        mediaId: number;
        title?: string;
        coverImage?: string | null;
        format?: string | null;
        seasonYear?: number | null;
        episodes?: number | null;
        files?: Array<{ path: string; name?: string; episode?: number; source?: string }>;
      }>;
      skipped?: Array<{ title?: string; episode?: number; reason?: string }>;
      watchingCount?: number;
      message?: string;
      error?: string;
    };
  },

  /** Episode files for one AniList media (AniList Search add flow). */
  anilistMediaEpisodes: async (body: {
    mediaId: number;
    count: number;
    startEpisode?: number;
    includeFtp?: boolean;
    title?: string;
    episodes?: number;
    format?: string;
    seasonYear?: number;
    coverImage?: string | null;
  }) => {
    const res = await fetch(url("/api/anilist/media_episodes"), {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        ...clientIdentityHeaders(),
      },
      body: JSON.stringify({
        mediaId: body.mediaId,
        count: body.count,
        startEpisode: body.startEpisode ?? 1,
        includeFtp: body.includeFtp ?? false,
        title: body.title,
        episodes: body.episodes,
        format: body.format,
        seasonYear: body.seasonYear,
        coverImage: body.coverImage,
      }),
    });
    return (await res.json()) as {
      ok: boolean;
      added?: Array<{
        path: string;
        name?: string;
        episode?: number;
        title?: string;
        mediaId?: number;
        source?: string;
        remote?: string;
      }>;
      shows?: Array<{
        mediaId: number;
        title?: string;
        coverImage?: string | null;
        format?: string | null;
        seasonYear?: number | null;
        episodes?: number | null;
        files?: Array<{ path: string; name?: string; episode?: number; source?: string }>;
      }>;
      skipped?: Array<{ title?: string; episode?: number; reason?: string }>;
      message?: string;
      error?: string;
    };
  },

  /** `afterRow` adds the episode after the one `source` has; otherwise `username` adds the one after their progress. */
  anilistNextEpisode: async (source: string, opts: { username?: string; afterRow?: boolean }) => {
    const res = await fetch(url("/api/anilist_next_episode"), {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        ...clientIdentityHeaders(),
      },
      body: JSON.stringify({
        source,
        username: opts.username,
        afterRow: opts.afterRow,
      }),
    });
    const data = (await res.json()) as {
      ok: boolean;
      name?: string;
      episode?: number;
      progress?: number;
      message?: string;
      error?: string;
      anilistTitle?: string;
      mediaId?: number | null;
      match?: "anilist" | "title";
    };
    return data;
  },

  /** mpv IPC: list tracks and qualities (available:false when no socket). */
  mpvTracks: () => getJson<MpvTracks>("/api/mpv/tracks"),

  /** mpv IPC: set a track or the edition; id null disables a track, an edition needs an id. */
  mpvSetTrack: (type: "edition" | "video" | "audio" | "sub", id: number | null) =>
    postJson<Partial<MpvTracks> & { ok?: boolean }>("/api/mpv/track", { type, id }),

  /** mpv IPC: chapter list + current index (available:false when no socket). */
  mpvChapters: () =>
    getJson<{
      available: boolean;
      path?: string | null;
      chapters: MpvChapter[];
      chapter: number | null;
      count: number;
      error?: string;
    }>("/api/mpv/chapters"),

  /**
   * mpv-native chapter seek.
   * Pass { index } for absolute, or { delta: ±1 } for mpv `add chapter`.
   */
  mpvSetChapter: (arg: number | { index?: number; delta?: number }) => {
    const body =
      typeof arg === "number"
        ? { index: arg }
        : arg.delta != null
          ? { delta: arg.delta }
          : { index: arg.index };
    return postJson<{
      ok?: boolean;
      available?: boolean;
      path?: string | null;
      chapters?: MpvChapter[];
      chapter?: number | null;
      count?: number;
      error?: string;
    }>("/api/mpv/chapter", body);
  },

  /**
   * Ask the host to open an http(s) URL in the system default browser.
   * Only available on the loopback host (app-mode external links).
   */
  openUrl: (url: string) =>
    postJson<{ ok?: boolean; error?: string }>("/api/open_url", { url }),
};

export type MpvTrack = {
  id: number;
  type: "video" | "audio" | "sub";
  lang?: string | null;
  title?: string | null;
  selected?: boolean;
  label: string;
};

export type MpvEdition = { id: number; title: string };

export type MpvTracks = {
  available: boolean;
  video: MpvTrack[];
  audio: MpvTrack[];
  sub: MpvTrack[];
  vid: number | null;
  aid: number | null;
  sid: number | null;
  /** The qualities of a yt-dlp link or an HLS playlist, empty for any other file. */
  editions: MpvEdition[];
  edition: number | null;
  error?: string;
};

export type MpvChapter = {
  index: number;
  /** Start time in seconds. */
  time: number;
  title?: string | null;
};

export type MediaListEntry = {
  name: string;
  type: "dir" | "file";
};

export type MediaSearchHit = {
  name: string;
  type: "file";
  /** Index into the configured media roots. */
  root: number;
  /** Path relative to the media root, with `/` separators. */
  rel: string;
};

export type FtpSearchHit = {
  name: string;
  path: string;
  source: string;
};
