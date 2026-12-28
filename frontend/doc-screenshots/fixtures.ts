/**
 * The made-up backend state the documentation screenshots show.
 *
 * Every show, user and account name here is invented, and the covers are
 * abstract SVGs from `assets/`. The state is static: the mock server answers
 * every request and every event stream with the same values, so that the light
 * and dark captures of a view show identical content.
 */
import type { konkikaiApi } from "../src/lib/player/api.ts";
import type { AnilistMediaDetails, AnilistAccount, ParseDisplay } from "../src/lib/player/api.ts";
import type { DownloadsPayload } from "../src/lib/player/downloads.ts";
import type { NotificationLogPage } from "../src/lib/player/notification-log.ts";
import type { PlaylistPayload } from "../src/lib/player/server-samples.ts";

type Api = typeof konkikaiApi;
type Payload<K extends keyof Api> = Api[K] extends (...args: never[]) => Promise<infer T> ? T : never;

/** The moment the captures show; the capture freezes the browser clock to it. */
export const FIXED_TIME = new Date("2026-04-17T21:14:00Z");

export const SERVER = "syncplay.example.org:8999";
export const ROOM = "friday-anime";
export const SELF_NAME = "you";
export const ANILIST_USER = "tsubame";

type Show = {
  mediaId: number;
  title: string;
  cover: string;
  episodes: number;
  /** The account's AniList progress, which colours the episode numbers. */
  progress: number;
  status: "CURRENT" | "PAUSED" | "PLANNING" | "COMPLETED" | "DROPPED";
};

const SHOWS = {
  x: {
    mediaId: 170001,
    title: "Example Show X",
    cover: "/thumb/cover-example-show-x.svg",
    episodes: 12,
    progress: 4,
    status: "CURRENT",
  },
  lantern: {
    mediaId: 170002,
    title: "Paper Lantern Days",
    cover: "/thumb/cover-paper-lantern-days.svg",
    episodes: 13,
    progress: 1,
    status: "CURRENT",
  },
  harbor: {
    mediaId: 170003,
    title: "Starlit Harbor",
    cover: "/thumb/cover-starlit-harbor.svg",
    episodes: 24,
    progress: 7,
    status: "PAUSED",
  },
} satisfies Record<string, Show>;

function episodeFile(show: Show, episode: number): string {
  const ep = String(episode).padStart(2, "0");
  return `[Kumo] ${show.title} - ${ep} (1080p).mkv`;
}

const FRIDAY_START = `${"-".repeat(25)}[Friday]${"-".repeat(25)}`;
const FRIDAY_END = `${"-".repeat(25)}[/Friday]${"-".repeat(25)}`;

type Entry = { file: string; show: Show; episode: number; episodeTitle?: string };

function entry(show: Show, episode: number, episodeTitle?: string): Entry {
  return { file: episodeFile(show, episode), show, episode, episodeTitle };
}

/**
 * With the progress above and Example Show X 5 playing, the episode numbers show
 * every AniList colour: Paper Lantern Days 2 above the current item was skipped (red),
 * Paper Lantern Days 3 then misses it (yellow), Starlit Harbor 7 is watched (blue),
 * and the next episodes for AniList are green.
 */
const ENTRIES: Entry[] = [
  entry(SHOWS.lantern, 2),
  entry(SHOWS.x, 5, "The Lighthouse Letter"),
  entry(SHOWS.x, 6),
  entry(SHOWS.lantern, 3),
  entry(SHOWS.x, 7),
  entry(SHOWS.harbor, 7),
  entry(SHOWS.harbor, 8),
  entry(SHOWS.harbor, 9),
  entry(SHOWS.harbor, 10),
  entry(SHOWS.x, 8),
];

const ENTRY_BY_FILE = new Map(ENTRIES.map((e) => [e.file, e]));

const CURRENT = ENTRIES[1]!;
/** Still downloading: the Partial badge and the downloads ring. */
const PARTIAL = ENTRIES[7]!;
/** Not under any media directory: the Missing badge. */
const MISSING = ENTRIES[9]!;

// As the backend's `move_to_played` writes them into a list without other markers.
const PLAYED_START = `${"-".repeat(25)}[played]${"-".repeat(25)}`;
const PLAYED_END = `${"-".repeat(25)}[/played]${"-".repeat(26)}`;

/**
 * The `GET /api/subplaylists` snapshot with two lists set up; the main tab is selected.
 * Example Show X 6 after the playing row is also in "Cozy", and Paper Lantern Days 2 above it
 * in the played section of "Isekai backlog", so the main playlist shows both badge styles.
 * The entries are named through `ENTRIES`, as `PLAYLIST_FILES` is declared further down.
 */
export const SUBPLAYLISTS = {
  state: "ready",
  reason: null,
  room: ROOM,
  persistent: true,
  max_room_name_length: 35,
  has_metadata: true,
  lists: [
    { id: "cozy", name: "Cozy" },
    { id: "isekai-backlog", name: "Isekai backlog" },
  ],
  played_rule: { position_percent: 50.0, played_percent: 25.0 },
  contents: {
    cozy: {
      playlist: [ENTRIES[2]!.file, episodeFile(SHOWS.lantern, 4), episodeFile(SHOWS.lantern, 5)],
      displays: {},
    },
    "isekai-backlog": {
      playlist: [
        PLAYED_START,
        ENTRIES[0]!.file,
        PLAYED_END,
        episodeFile(SHOWS.harbor, 11),
        episodeFile(SHOWS.harbor, 12),
      ],
      displays: {},
    },
  },
  loading: [],
};

const PLAYLIST_FILES = [
  ...ENTRIES.slice(0, 5).map((e) => e.file),
  FRIDAY_START,
  ...ENTRIES.slice(5, 9).map((e) => e.file),
  FRIDAY_END,
  MISSING.file,
];

/** The display fields the backend reads from the file names of the playlist; markers have none. */
function playlistDisplays(files: string[]): Record<string, ParseDisplay | null> {
  const displays: Record<string, ParseDisplay | null> = {};
  for (const file of files) {
    const e = ENTRY_BY_FILE.get(file);
    if (!e) continue;
    displays[file] = {
      title: e.show.title,
      episode: e.episode,
      episodeTitle: e.episodeTitle ?? null,
      year: null,
      kind: null,
    };
  }
  return displays;
}

export const PLAYLIST: PlaylistPayload = {
  playlist: PLAYLIST_FILES,
  displays: playlistDisplays(PLAYLIST_FILES),
  current_item: CURRENT.file,
};

const DURATION = 1420;
const POSITION = 742;

export const STATUS: Payload<"status"> = {
  result: "Playing",
  // mpv's `media-title`: the title tag of the file, else its name.
  title: `${CURRENT.show.title} - 05 - The Lighthouse Letter`,
  artist: "",
  length: DURATION,
  position: POSITION,
  volume: 0.85,
  muted: false,
  thumbnail: "/thumb/video-frame.svg",
};

export const CHAPTERS: Payload<"mpvChapters"> = {
  available: true,
  path: CURRENT.file,
  chapters: [
    { index: 0, time: 0, title: "Opening" },
    { index: 1, time: 90, title: "Part A" },
    { index: 2, time: 655, title: "Part B" },
    { index: 3, time: 1290, title: "Ending" },
    { index: 4, time: 1380, title: "Preview" },
  ],
  chapter: 2,
  count: 5,
};

// mpv labels tracks as "<lang> <middle dot> <title>", see `_normalize_track` in `mpv/ipc.py`.
const DOT = " · ";

export const TRACKS: Payload<"mpvTracks"> = {
  available: true,
  video: [
    { id: 1, type: "video", lang: null, title: null, selected: true, label: "1920x1080" },
  ],
  audio: [
    { id: 1, type: "audio", lang: "jpn", title: "Stereo", selected: true, label: `jpn${DOT}Stereo` },
    { id: 2, type: "audio", lang: "eng", title: "Stereo", selected: false, label: `eng${DOT}Stereo` },
  ],
  sub: [
    { id: 1, type: "sub", lang: "eng", title: "Full", selected: true, label: `eng${DOT}Full` },
    { id: 2, type: "sub", lang: "eng", title: "Signs & Songs", selected: false, label: `eng${DOT}Signs & Songs` },
  ],
  vid: 1,
  aid: 1,
  sid: 1,
  editions: [],
  edition: null,
};

const FILE_SIZE = 1_386_217_472;

export const ROOM_STATE: Payload<"room"> = {
  ok: true,
  room: ROOM,
  server: SERVER,
  self_name: SELF_NAME,
  motd: "Welcome to the example Syncplay server.\nRooms are cleaned up after a week of inactivity.",
  users: [
    {
      name: SELF_NAME,
      file: CURRENT.file,
      file_size: FILE_SIZE,
      file_duration: DURATION,
      file_matches: true,
      size_matches: null,
      duration_matches: null,
      position: POSITION,
      paused: false,
      ready: true,
      is_self: true,
    },
    {
      name: "aki",
      file: CURRENT.file,
      file_size: FILE_SIZE,
      file_duration: DURATION,
      file_matches: true,
      size_matches: true,
      duration_matches: true,
      position: POSITION - 0.4,
      paused: false,
      ready: true,
      is_self: false,
    },
    {
      // Same file name, another size: the amber note on the room card's chip.
      name: "ren",
      file: CURRENT.file,
      file_size: FILE_SIZE + 21_495_808,
      file_duration: DURATION,
      file_matches: true,
      size_matches: false,
      duration_matches: true,
      position: POSITION + 0.2,
      paused: false,
      ready: true,
      is_self: false,
    },
    {
      // Another file: the red chip and the file line below the chips.
      name: "mio",
      file: `[Hoshi] ${CURRENT.show.title} - ${String(CURRENT.episode).padStart(2, "0")} [1080p][AAC].mkv`,
      file_size: 1_202_716_672,
      file_duration: DURATION + 1,
      file_matches: false,
      size_matches: null,
      duration_matches: null,
      position: POSITION - 0.1,
      paused: false,
      ready: true,
      is_self: false,
    },
  ],
  last_pause: { by: "ren", position: 655, at: FIXED_TIME.getTime() / 1000 - 140 },
  connected: true,
};

export const ROOM_LOG: Payload<"roomLog"> = {
  ok: true,
  log: [
    `[21:02:11] Connected to ${SERVER.replace(/:8999$/, "")}/${ROOM} as ${SELF_NAME}`,
    "[21:02:11] Successfully connected to server",
    "[21:02:12] aki is in the room",
    "[21:02:12] playlist loaded (12 items)",
    "[21:03:40] ren is in the room",
    `[21:03:52] aki changed the playlist selection to '${CURRENT.file}'`,
    "[21:04:30] <ren> snacks are ready, starting in a minute",
    // Long enough to wrap: the continuation lines up after the timestamp.
    `[21:05:02] aki moved '[SubsPlus+] ${SHOWS.harbor.title} - S01E09v2 (AMZN WEB-DL 1080p AVC EAC3) [8BEEC3C6].mkv' from position 8 to 7 (+1)`,
    "[21:11:46] ren paused at 10:55",
    "[21:12:05] aki unpaused",
  ],
};

export const ROOM_SYNC: Payload<"roomSync"> = {
  ok: true,
  room_position: POSITION,
  room_paused: false,
  set_by: "aki",
  position: POSITION + 0.03,
  paused: false,
  rtt: 0.021,
  age_s: 0.6,
};

export const DOWNLOADS: DownloadsPayload = {
  configured: true,
  items: [
    {
      path: `/anime/${SHOWS.harbor.title}/${PARTIAL.file}`,
      name: PARTIAL.file,
      status: "downloading",
      bytes: 612_368_384,
      total: 1_402_994_688,
      error: null,
      retryable: false,
    },
  ],
};

export const NOTIFICATIONS: NotificationLogPage = { ok: true, seq: 0, entries: [] };

export const SETTINGS: Payload<"appSettings"> = {
  ok: true,
  ftpHost: "sftp.example.org",
  ftpUser: "alice",
  ftpDownloadDir: "~/Videos/anime",
  searchScript: "",
  ftpIndexRoot: "",
  maxConcurrentDownloads: "",
  downloadSpeedLimit: "",
  mpvPath: "",
  mpvArgs: "",
  anilistSync: "true",
  anilistPositionPercent: "50",
  anilistPlayedPercent: "25",
};

export const SYNCPLAY_ROOM: Payload<"syncplayRoom"> = {
  ok: true,
  room: ROOM,
  name: SELF_NAME,
  connected: true,
  server: SERVER,
};

export const SYNCPLAY_RECENT_ROOMS: Payload<"syncplayRecentRooms"> = {
  ok: true,
  rooms: [
    { server: SERVER, room: ROOM },
    { server: SERVER, room: "movie-night" },
  ],
};

const SYNC_STATE = { enabled: true, forced: false, heldHere: false, offEpoch: 0, holders: [] };

export const ANILIST_AUTH: Payload<"anilistAuthStatus"> = {
  ok: true,
  loggedIn: true,
  configured: true,
  username: ANILIST_USER,
  userId: 5_550_001,
  avatar: "/thumb/avatar.svg",
  sync: SYNC_STATE,
  watchEnabled: true,
  notice: null,
};

const ACCOUNTS: AnilistAccount[] = [
  {
    userId: 5_550_001,
    username: ANILIST_USER,
    avatar: "/thumb/avatar.svg",
    host: true,
    enabled: true,
    forced: false,
    here: true,
    devices: [{ label: "Linux - Chrome", local: true, holding: false, here: true }],
  },
];

export const ANILIST_ACCOUNTS: Payload<"anilistAccounts"> = { ok: true, accounts: ACCOUNTS };

type MatchResult = Payload<"anilistMatchBatch">["results"][string];

function matchFor(source: string): MatchResult {
  const e = ENTRY_BY_FILE.get(source);
  if (!e) return { matched: false, episode: null, target: null };
  return {
    matched: true,
    id: e.show.mediaId,
    title: e.show.title,
    names: { english: e.show.title, romaji: e.show.title },
    mode: "single",
    url: `https://anilist.co/anime/${e.show.mediaId}`,
    coverImage: e.show.cover,
    episode: e.episode,
    target: { mediaId: e.show.mediaId, episode: e.episode, coverImage: e.show.cover },
  };
}

export function matchBatch(sources: string[]): Payload<"anilistMatchBatch"> {
  return {
    ok: true,
    results: Object.fromEntries(sources.map((s) => [s, matchFor(s)])),
    retryAfter: null,
  };
}

export function listStatus(mediaIds: number[]): Payload<"anilistListStatus"> {
  const shows: Show[] = Object.values(SHOWS);
  const results: Payload<"anilistListStatus">["results"] = {};
  for (const id of mediaIds) {
    const show = shows.find((s) => s.mediaId === id);
    if (!show) continue;
    results[String(id)] = {
      inList: true,
      progress: show.progress,
      status: show.status,
      score: 0,
      episodes: show.episodes,
    };
  }
  return { ok: true, results, scoreFormat: "POINT_10" };
}

export function mediaAvailable(names: string[]): Payload<"mediaAvailable"> {
  return {
    available: Object.fromEntries(names.map((n) => [n, n !== MISSING.file])),
    partial: Object.fromEntries(names.map((n) => [n, n === PARTIAL.file])),
  };
}

export function mediaDetails(id: number): AnilistMediaDetails | null {
  const show = Object.values(SHOWS).find((s) => s.mediaId === id);
  if (!show) return null;
  return {
    id,
    siteUrl: `https://anilist.co/anime/${id}`,
    title: { romaji: show.title, english: show.title, native: null, userPreferred: show.title },
    keyVisual: show.cover,
    color: "#6f9bd8",
    format: "TV",
    status: "RELEASING",
    episodes: show.episodes,
    duration: 24,
    season: "SPRING",
    seasonYear: 2026,
    averageScore: 78,
    genres: ["Adventure", "Comedy", "Slice of Life"],
    synonyms: [],
    studios: ["Studio Placeholder"],
    nextAiring: { episode: 7, airingAt: FIXED_TIME.getTime() / 1000 + 3 * 86400 + 5400 },
    synopsis:
      `${show.title} follows four friends who restore an old lighthouse`
      + " and keep finding letters that nobody remembers writing.\n\n"
      + "An invented series for the konkikai documentation.",
  };
}
