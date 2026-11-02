import { create } from "zustand";
import {
  eventsUrl,
  playerctlApi,
  refreshClientDeviceHint,
  type PlayerStatus,
} from "./api";
import {
  openEventStream,
  streamHasTopic,
  type StreamTopic,
} from "./event-stream";
import {
  clamp,
  parseMediaInput,
  isResolvableVideoUrl,
  mediaBasename,
  isNetworkMediaPath,
} from "./format";
import {
  displayFromAniparse,
  displayFromRegex,
  joinSubParts,
  type AniparsePayload,
} from "./aniparse-display";
import {
  parsePlaylistMarker,
  renameSectionMarker,
  sanitizeSectionName,
  sectionEnds,
  moveWithSections,
  wrapInSection,
} from "./playlist-markers";
import { confirmsBackwardSample, type BackwardSample } from "./backward-sample";

import { PLAYERS, PREFERRED_PLAYERS, newItemId } from "./library";
import type {
  MediaItem,
  PlaybackStatus,
  PlayerId,
  SkipSeconds,
  ThemePreference,
} from "./types";

export interface PlayerRuntime {
  status: PlaybackStatus;
  position: number;
  volume: number;
  muted: boolean;
  /** The player reports and sets mute itself; otherwise mute is emulated with volume 0. */
  nativeMute: boolean;
  /** Volume before an emulated mute, for unmute. */
  volumeBeforeMute: number;
  title: string;
  artist: string;
  duration: number;
  thumbnail?: string;
  startedAt: number | null;
  basePosition: number;
}

export interface PlayerStoreState {
  selectedPlayer: string;
  availablePlayers: string[];
  playlist: MediaItem[];
  /** Raw Syncplay paths (same order as playlist). */
  playlistPaths: string[];
  currentIndex: number;
  skipSeconds: SkipSeconds;
  theme: ThemePreference;
  keepAwake: boolean;
  mediaSessionReady: boolean;
  /** When false, silent-audio / Media Session is not started (saves battery). */
  mediaSessionEnabled: boolean;
  showRemaining: boolean;
  /** Backend reachable; false after consecutive poll failures. */
  backendOnline: boolean;
  /**
   * True only when the page was loaded via the loopback listener.
   * Set once from /api/capabilities; LAN clients never get true.
   */
  isLocal: boolean;
  /**
   * Shared server setting: Syncplay autoplay (virtual ready client on the server).
   * Not persisted in the browser — refreshed from playlist/status polls.
   */
  autoplay: boolean;
  /** mpv chapter markers for the current file (empty when unavailable). */
  chapters: { index: number; time: number; title?: string | null }[];
  /** Current mpv chapter index, or null if unknown / no chapters. */
  chapterIndex: number | null;
  /** mpv `path` the chapters list belongs to — drop markers when it changes. */
  chaptersPath: string | null;
  players: Record<string, PlayerRuntime>;

  selectPlayer: (id: string) => void;
  playPause: () => void;
  play: () => void;
  pause: () => void;
  previous: () => void;
  next: () => void;
  /** Always previous playlist item (ignore chapters). */
  playlistPrevious: () => void;
  /** Always next playlist item (ignore chapters). */
  playlistNext: () => void;
  seekRelative: (delta: number) => void;
  seekAbsolute: (seconds: number) => void;
  setVolume: (value: number) => void;
  toggleMute: () => void;
  setPlaylistIndex: (index: number) => void;
  reorderPlaylist: (from: number, to: number) => void;
  /**
   * Play next / queue: insert after the playing row, or — when the item is at
   * or below a separator (10+ leading '-') — park just above that separator.
   * Items already above the separator always use true play-next.
   */
  playNext: (id: string) => void;
  /** Move item to the end of the Syncplay playlist. */
  moveToEnd: (id: string) => void;
  /**
   * Bulk play next / queue: same rules as playNext — park above the separator
   * only when some selection sits at/below it; otherwise after the playing row.
   */
  playNextMany: (ids: string[]) => void;
  /** Bulk: move selected ids to the end, preserving relative order. */
  moveToEndMany: (ids: string[]) => void;
  /** Bulk: remove selected ids in one playlist write. */
  removeMany: (ids: string[]) => void;
  /**
   * Bulk: move selected ids as one block.
   * `to` is the destination index in the list *after* the selected rows are
   * removed (0 = before first remaining item).
   */
  reorderMany: (ids: string[], to: number) => void;
  /**
   * Wrap the selected rows in a new section named `name`, moved to the first
   * selected row, or insert an empty section in front of index `at`.
   * Returns false when nothing was changed.
   */
  insertSection: (name: string, ids: string[], at?: number) => boolean;
  /**
   * Move rows that include whole sections as one block, `to` counted as for
   * `reorderMany`, adding the closing markers that keep every section's rows.
   */
  moveWithSections: (ids: string[], to: number) => void;
  addToPlaylist: (input: string) => MediaItem | null;
  /** Insert path at index (clamped). Basename-only for local files is caller's job. */
  insertIntoPlaylist: (index: number, input: string) => MediaItem | null;
  removeFromPlaylist: (id: string) => void;
  /** Replace original playlist line (id) with a new raw string. */
  updatePlaylistItem: (id: string, nextRaw: string) => void;
  /**
   * Rename the section starting at row `id`, in its start and closing marker.
   * Returns false when nothing was changed.
   */
  renameSection: (id: string, name: string) => boolean;
  setSkipSeconds: (value: SkipSeconds) => void;
  setTheme: (theme: ThemePreference) => void;
  setKeepAwake: (value: boolean) => void;
  toggleRemaining: () => void;
  tick: () => void;
  setMediaSessionReady: (value: boolean) => void;
  setMediaSessionEnabled: (value: boolean) => void;
  /** Toggle shared Syncplay autoplay on the server (optimistic + confirm). */
  setAutoplay: (value: boolean) => void;
  refreshChapters: () => Promise<void>;
  refreshSelected: () => Promise<void>;
  refreshPlayers: () => Promise<void>;
  refreshPlaylist: () => Promise<void>;
}

function emptyRuntime(): PlayerRuntime {
  return {
    status: "Stopped",
    position: 0,
    volume: 0.7,
    muted: false,
    nativeMute: false,
    volumeBeforeMute: 0.7,
    title: "",
    artist: "",
    duration: 0,
    thumbnail: undefined,
    startedAt: null,
    basePosition: 0,
  };
}

function normalizeStatus(raw: string | null | undefined): PlaybackStatus {
  if (raw === "Playing" || raw === "Paused" || raw === "Stopped") return raw;
  return "Stopped";
}

const AUDIO_EXT_RE = /\.(mp3|flac|m4a|aac|ogg|opus|wav)(\?|$)/i;
/** Soft cap so long-running sessions cannot grow the cache without bound. */
const PATH_ITEM_CACHE_MAX = 500;
const pathItemCache = new Map<string, MediaItem>();

function pathToMediaItem(path: string, _index?: number): MediaItem {
  const cached = pathItemCache.get(path);
  if (cached) return cached;

  const parsed = parseMediaInput(path);
  const base = mediaBasename(path);
  const audio = AUDIO_EXT_RE.test(base) || AUDIO_EXT_RE.test(path);
  // Platform URLs (YouTube…): keep parseMediaInput title — never aniparse.
  // Local paths and direct media URLs: regex on basename only.
  let title = parsed.title || base || path;
  let subtitle = parsed.subtitle;
  let episodeLabel: string | undefined;
  if (!isResolvableVideoUrl(path)) {
    const local = displayFromRegex(base);
    if (local.title) title = local.title;
    episodeLabel = local.episodeLabel;
    const regexSub = joinSubParts(local.subParts) || undefined;
    subtitle = parsed.isUrl ? parsed.subtitle || regexSub : regexSub;
  }
  const item: MediaItem = {
    id: path,
    title,
    artist: subtitle || "",
    duration: 0,
    source: path,
    kind: audio ? "audio" : "video",
    year: parsed.year,
    episodeLabel,
    subtitle,
  };
  if (pathItemCache.size >= PATH_ITEM_CACHE_MAX) {
    // Map keeps insertion order — drop oldest entry.
    const oldest = pathItemCache.keys().next().value;
    if (oldest != null) pathItemCache.delete(oldest);
  }
  pathItemCache.set(path, item);
  return item;
}

/**
 * Playlist line treated as a section separator: starts with at least ten '-'.
 * Typical Syncplay room lines look like "--------------------------------------------------------".
 */
export function isPlaylistSeparator(path: string): boolean {
  return /^\s*-{10,}/.test(path);
}


/**
 * Index of the uppermost (first) separator among `paths`, skipping any indices
 * listed in `excludeIndices`. Returns -1 when none are present.
 */
function findUppermostSeparatorIndex(
  paths: string[],
  excludeIndices?: ReadonlySet<number>,
): number {
  for (let i = 0; i < paths.length; i++) {
    if (excludeIndices?.has(i)) continue;
    if (isPlaylistSeparator(paths[i]!)) return i;
  }
  return -1;
}

/** True when the playlist has a separator line (append lands in the queue zone). */
export function playlistHasSeparator(paths: string[]): boolean {
  return findUppermostSeparatorIndex(paths) >= 0;
}

/**
 * True when "play next" parks above the uppermost separator (queue), not
 * immediately after the playing item. Items already above the separator use
 * true play-next instead.
 */
export function isQueueAboveSeparatorAction(
  fromIndex: number,
  paths: string[],
): boolean {
  if (fromIndex < 0 || fromIndex >= paths.length) return false;
  const sep = findUppermostSeparatorIndex(paths, new Set([fromIndex]));
  if (sep < 0) return false;
  // Already above the separator → real play-next, not queue.
  return fromIndex >= sep;
}

/** Multi-select: queue if any selected row is at/below the separator. */
export function isQueueAboveSeparatorActionMany(
  indices: number[],
  paths: string[],
): boolean {
  if (indices.length === 0) return false;
  const exclude = new Set(indices);
  const sep = findUppermostSeparatorIndex(paths, exclude);
  if (sep < 0) return false;
  return indices.some((i) => i >= sep);
}

/**
 * Rebuild playlist rows from Syncplay paths, reusing previous MediaItem
 * objects (and their aniparse / yt-dlp titles) whenever the path is unchanged.
 * Only brand-new paths pay for parseMediaInput / regex.
 */
function playlistFromPaths(paths: string[], prev: MediaItem[]): MediaItem[] {
  if (paths.length === 0) return [];
  const prevBySource = new Map<string, MediaItem>();
  for (const item of prev) prevBySource.set(item.source, item);
  const out: MediaItem[] = new Array(paths.length);
  for (let i = 0; i < paths.length; i++) {
    const p = paths[i]!;
    out[i] = prevBySource.get(p) ?? pathToMediaItem(p, i);
  }
  return out;
}

/** Failed resolve attempts — do not retry until process reload. */
const failedTitleKeys = new Set<string>();
const inFlightTitleKeys = new Set<string>();
let titleResolveInFlight: Promise<void> | null = null;

function titleResolveKey(source: string) {
  return source.trim();
}

function isPlaceholderTitle(title: string) {
  return /^(YouTube|Vimeo|X|Reddit) video$/i.test(title);
}

/**
 * Preserve yt-dlp / aniparse titles when a caller still builds rows via
 * pathToMediaItem (add/update). Prefer playlistFromPaths for full rebuilds.
 */
function mergeResolvedTitles(
  next: MediaItem[],
  prev: MediaItem[],
): MediaItem[] {
  if (prev.length === 0) return next;
  const prevBySource = new Map(prev.map((i) => [i.source, i]));
  let changed = false;
  const out = next.map((item) => {
    const was = prevBySource.get(item.source);
    if (!was) return item;
    const basename = mediaBasename(item.source);
    let title = item.title;
    let episodeLabel = item.episodeLabel;
    let subtitle = item.subtitle;
    let artist = item.artist;
    if (was.title && was.title !== basename) title = was.title;
    if (was.episodeLabel) episodeLabel = was.episodeLabel;
    if (was.subtitle) {
      subtitle = was.subtitle;
      artist = was.subtitle;
    }
    if (
      title === item.title &&
      episodeLabel === item.episodeLabel &&
      subtitle === item.subtitle &&
      artist === item.artist
    ) {
      // Prefer the previous object identity when nothing changed.
      return was.source === item.source && was.title === title ? was : item;
    }
    changed = true;
    return { ...item, title, episodeLabel, subtitle, artist };
  });
  return changed ? out : next;
}

/** Resolve allowlisted http(s) titles once via Flask → yt-dlp -J. */

const aniparseDone = new Set<string>();
const aniparseInFlight = new Set<string>();
let aniparseBatch: Promise<void> | null = null;

/** Ignore server position/status until this time (ms since epoch) after local seeks/play. */
let localTrustUntil = 0;
let pendingRefreshSelected = false;
const LOCAL_TRUST_MS = 1000;
/**
 * Bumped on each status request and when a tab becomes visible again so a
 * late response from a frozen mobile tab cannot rewind the seek bar.
 */
let statusPollSeq = 0;
/** Reject server samples this many seconds behind the local playing clock. */
const STALE_BACKWARD_S = 4;
/** Last sample rejected as stale; a confirming successor is applied after all. */
let refusedBackwardSample: BackwardSample | null = null;
/** Monotonic id so stale chapter-seek responses cannot rewind the UI. */
let chapterSeekSeq = 0;

function grantLocalTrust(ms = LOCAL_TRUST_MS) {
  localTrustUntil = Date.now() + ms;
}

/**
 * Ignore sampled volume and mute until this time (ms since epoch) after a
 * local change, kept apart from `localTrustUntil` so that moving the volume
 * slider does not also freeze the seek bar.
 */
let volumeTrustUntil = 0;

function grantVolumeTrust() {
  volumeTrustUntil = Date.now() + LOCAL_TRUST_MS;
}

/**
 * Ignore server playlist current_item until confirmed or this deadline.
 * Syncplay index changes can lag well past the 3s status poll / 12s playlist poll.
 */
let playlistIndexTrustUntil = 0;
/** Index we optimistically selected; clear trust early when server matches. */
let playlistIndexTrusted: number | null = null;
/** Max hold even if server never confirms (ms). */
const PLAYLIST_INDEX_TRUST_MS = 20_000;

function grantPlaylistIndexTrust(index: number, ms = PLAYLIST_INDEX_TRUST_MS) {
  playlistIndexTrusted = index;
  playlistIndexTrustUntil = Date.now() + ms;
}

function clearPlaylistIndexTrust() {
  playlistIndexTrusted = null;
  playlistIndexTrustUntil = 0;
}

async function enrichPlaylistWithAniparse() {
  if (aniparseDone.has("__unavailable__")) return;
  if (aniparseBatch) return aniparseBatch;
  aniparseBatch = (async () => {
    const items = usePlayerStore.getState().playlist;
    type Pending = { key: string; basename: string };
    const pending: Pending[] = [];

    for (const item of items) {
      // yt-dlp platforms only — direct media URLs still get basename aniparse.
      if (isResolvableVideoUrl(item.source)) continue;
      const key = item.source;
      if (aniparseDone.has(key) || aniparseInFlight.has(key)) continue;

      const basename = mediaBasename(key);
      if (!basename || (basename === key && isNetworkMediaPath(key))) {
        // Could not extract a filename from a network path — skip.
        aniparseDone.add(key);
        continue;
      }
      // Already enriched (series title + episode) — skip network.
      if (item.title && item.title !== basename && item.episodeLabel) {
        aniparseDone.add(key);
        continue;
      }
      pending.push({ key, basename });
    }


    if (pending.length === 0) return;

    for (const p of pending) aniparseInFlight.add(p.key);

    const allUpdates = new Map<
      string,
      { title: string | null; episodeLabel?: string; subtitle?: string }
    >();

    try {
      const CHUNK = 150;
      for (let i = 0; i < pending.length; i += CHUNK) {
        const chunk = pending.slice(i, i + CHUNK);
        const names = chunk.map((p) => p.basename);
        let batch: Awaited<ReturnType<typeof playerctlApi.parseMediaBatch>>;
        try {
          batch = await playerctlApi.parseMediaBatch(names);
        } catch {
          // Soft fail — leave keys out of aniparseDone so a later poll retries
          continue;
        }

        if (!batch.available) {
          aniparseDone.add("__unavailable__");
          return;
        }

        const results = batch.results ?? {};
        for (const { key, basename } of chunk) {
          const entry = results[basename];
          if (!entry) {
            // No parse for this name — do not hammer the server every cycle.
            aniparseDone.add(key);
            continue;
          }
          const disp = displayFromAniparse(
            {
              available: true,
              parsed: entry.parsed,
              confidence: entry.confidence,
            },
            basename,
          );
          aniparseDone.add(key);
          if (!disp) continue;
          if (!disp.title && !disp.episodeLabel && disp.subParts.length === 0) {
            continue;
          }
          allUpdates.set(key, {
            title: disp.title,
            episodeLabel: disp.episodeLabel,
            subtitle: joinSubParts(disp.subParts) || undefined,
          });
        }
      }

      // Single store write for the whole enrichment pass.
      if (allUpdates.size > 0) {
        usePlayerStore.setState((s) => {
          let any = false;
          const playlist = s.playlist.map((row) => {
            const u = allUpdates.get(row.source);
            if (!u) return row;
            any = true;
            return {
              ...row,
              title: u.title != null ? u.title : row.title,
              episodeLabel: u.episodeLabel ?? row.episodeLabel,
              subtitle: u.subtitle,
              artist: u.subtitle || row.artist || "",
            };
          });
          return any ? { playlist } : s;
        });
      }
    } finally {
      for (const p of pending) aniparseInFlight.delete(p.key);
    }
  })().finally(() => {
    aniparseBatch = null;
  });
  return aniparseBatch;
}

async function resolvePlaylistTitles() {
  if (titleResolveInFlight) return titleResolveInFlight;

  titleResolveInFlight = (async () => {
    const items = usePlayerStore.getState().playlist;
    const pending = items.filter((item) => {
      if (!isResolvableVideoUrl(item.source)) return false;
      const key = titleResolveKey(item.source);
      if (failedTitleKeys.has(key) || inFlightTitleKeys.has(key)) return false;
      return isPlaceholderTitle(item.title);
    });
    if (pending.length === 0) return;

    for (const item of pending) inFlightTitleKeys.add(titleResolveKey(item.source));

    // Parallel resolve (yt-dlp is server-side; a small pool is enough).
    const CONCURRENCY = 4;
    const titles = new Map<string, string>();
    let cursor = 0;

    async function worker() {
      while (cursor < pending.length) {
        const item = pending[cursor++]!;
        const key = titleResolveKey(item.source);
        try {
          const res = await playerctlApi.resolveTitle(item.source);
          if (res.title) titles.set(key, res.title);
          else failedTitleKeys.add(key);
        } catch {
          failedTitleKeys.add(key);
        } finally {
          inFlightTitleKeys.delete(key);
        }
      }
    }

    const pool = Array.from(
      { length: Math.min(CONCURRENCY, pending.length) },
      () => worker(),
    );
    await Promise.all(pool);

    if (titles.size === 0) return;

    usePlayerStore.setState((s) => {
      let any = false;
      const playlist = s.playlist.map((row) => {
        const t = titles.get(titleResolveKey(row.source));
        if (!t) return row;
        any = true;
        return { ...row, title: t };
      });
      return any ? { playlist } : s;
    });
  })().finally(() => {
    titleResolveInFlight = null;
  });

  return titleResolveInFlight;
}


/**
 * playerctl --list-all includes dormant Chromium MPRIS stubs that error on
 * `playerctl metadata`. Real tabs (YouTube, ARTE, …) succeed once media is active.
 * We only show players that currently answer metadata — re-probed on each refresh.
 */
function pickSelectedPlayer(names: string[], current: string): string {
  if (names.includes(current)) return current;
  if (names.includes("mpv")) return "mpv";
  const mpvLike = names.find((n) => n === "mpv" || n.startsWith("mpv."));
  if (mpvLike) return mpvLike;
  if (names.length) return names[0]!;
  return current || "mpv";
}

function looksLikeOurMediaSession(meta: {
  title?: string | null;
  artist?: string | null;
  album?: string | null;
} | null): boolean {
  if (!meta) return false;
  const album = (meta.album || "").trim();
  if (album === "PlayerCTL Remote") return true;
  const title = (meta.title || "").trim();
  const artist = (meta.artist || "").trim();
  return title === "PlayerCTL" && (artist === "PlayerCTL" || artist === "");
}

/** true if combined /api/status succeeds (same 400 gate as old metadata). */
async function playerReachable(name: string): Promise<boolean> {
  try {
    const snap = await playerctlApi.status(name);
    if (!snap || typeof snap !== "object") return false;
    if (snap.error) return false;
    if (looksLikeOurMediaSession(snap)) return false;
    return true;
  } catch {
    return false;
  }
}

async function filterReachablePlayers(names: string[]): Promise<string[]> {
  const flags = await Promise.all(names.map((n) => playerReachable(n)));
  return names.filter((_, i) => flags[i]);
}

const SETTINGS_KEY = "playerctl-web-settings-v1";

type PersistedSettings = {
  skipSeconds?: SkipSeconds;
  theme?: ThemePreference;
  keepAwake?: boolean;
  mediaSessionEnabled?: boolean;
  showRemaining?: boolean;
  selectedPlayer?: string;
};

let settingsCache: PersistedSettings | null = null;

function loadPersistedSettings(): PersistedSettings {
  if (settingsCache) return settingsCache;
  if (typeof window === "undefined") {
    settingsCache = {};
    return settingsCache;
  }
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    settingsCache = raw ? (JSON.parse(raw) as PersistedSettings) : {};
  } catch {
    settingsCache = {};
  }
  return settingsCache;
}

function persistSettings(patch: PersistedSettings) {
  if (typeof window === "undefined") return;
  try {
    const next = { ...loadPersistedSettings(), ...patch };
    settingsCache = next;
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(next));
  } catch {
    /* private mode / quota */
  }
}

const persisted = loadPersistedSettings();

function ensureRuntime(
  players: Record<string, PlayerRuntime>,
  id: string,
): Record<string, PlayerRuntime> {
  if (players[id]) return players;
  return { ...players, [id]: emptyRuntime() };
}

let pollInFlight = false;
let playlistInFlight = false;
let playersInFlight = false;
let pollFailures = 0;

export function getActiveTrack(args: {
  selectedPlayer: string;
  playlist: MediaItem[];
  currentIndex: number;
  players: Record<string, PlayerRuntime>;
}): MediaItem | null {
  const { selectedPlayer, playlist, currentIndex, players } = args;
  const runtime = players[selectedPlayer];
  // Always surface live metadata (incl. thumbnail) when the backend has any of it
  if (runtime && (runtime.title || runtime.artist || runtime.thumbnail)) {
    const fromPlaylist =
      playlist.length > 0
        ? playlist[clamp(currentIndex, 0, Math.max(0, playlist.length - 1))]
        : null;
    return {
      id: fromPlaylist?.id ?? `live-${selectedPlayer}`,
      title: runtime.title || fromPlaylist?.title || "Unknown Title",
      artist: runtime.artist || fromPlaylist?.artist || "Unknown Artist",
      duration: runtime.duration || fromPlaylist?.duration || 0,
      source: fromPlaylist?.source || runtime.title || selectedPlayer,
      kind: fromPlaylist?.kind ?? (selectedPlayer.startsWith("spotify") ? "audio" : "video"),
      year: fromPlaylist?.year,
      thumbnail: runtime.thumbnail || fromPlaylist?.thumbnail,
    };
  }
  if (selectedPlayer === "mpv" || selectedPlayer.startsWith("mpv")) {
    if (playlist.length === 0) return null;
    const idx = clamp(currentIndex, 0, playlist.length - 1);
    const item = playlist[idx] ?? null;
    if (!item) return null;
    if (runtime?.thumbnail) return { ...item, thumbnail: runtime.thumbnail };
    return item;
  }
  return null;
}

/** Index of the chapter that contains `position` (last chapter with time <= pos). */
function chapterIndexAt(
  position: number,
  chapters: { index: number; time: number }[],
): number {
  if (chapters.length === 0) return 0;
  let idx = 0;
  for (let i = 0; i < chapters.length; i++) {
    if (position + 0.05 >= chapters[i]!.time) idx = i;
    else break;
  }
  return idx;
}

/** Apply a chapter list payload from /api/mpv/chapters or chapter seek. */
function applyChapterPayload(data: {
  available?: boolean;
  path?: string | null;
  chapters?: { index?: number; time?: number; title?: string | null }[] | null;
  chapter?: number | null;
}): void {
  if (!data || data.available === false || !Array.isArray(data.chapters)) {
    usePlayerStore.setState({ chapters: [], chapterIndex: null, chaptersPath: null });
    return;
  }
  const path = typeof data.path === "string" && data.path ? data.path : null;
  const chapters = data.chapters
    .filter((c) => c && typeof c.time === "number" && Number(c.time) >= 0)
    .map((c, i) => ({
      index: typeof c.index === "number" ? c.index : i,
      time: Number(c.time),
      title: c.title ?? null,
    }));
  const chapterIndex =
    typeof data.chapter === "number" && data.chapter >= 0
      ? data.chapter
      : chapters.length
        ? chapterIndexAt(getDisplayPosition(usePlayerStore.getState()), chapters)
        : null;
  usePlayerStore.setState({ chapters, chapterIndex, chaptersPath: path });
}


function isMpvPlayer(id: string): boolean {
  return id === "mpv" || id.startsWith("mpv");
}

function notePollFailure(): void {
  pollFailures += 1;
  if (pollFailures >= 3) usePlayerStore.setState({ backendOnline: false });
}

/** Apply an `/api/status` sample, from a poll or the event stream. */
function applyStatusPayload(id: string, snap: PlayerStatus): void {
  const status = normalizeStatus(snap.result);
  const serverPosition = Number(snap.position) || 0;
  const duration = Number(snap.length) || 0;
  const nativeMute = typeof snap.muted === "boolean";
  const thumb = playerctlApi.thumbUrl(snap.thumbnail) ?? undefined;
  const trusting = Date.now() < localTrustUntil;
  const trustingVolume = Date.now() < volumeTrustUntil;
  let durationChanged = false;

  usePlayerStore.setState((s) => {
    const players = ensureRuntime(s.players, id);
    const prev = players[id]!;
    const nextThumb = thumb ?? prev.thumbnail ?? playerctlApi.pendingThumb(id);
    const volume =
      !trustingVolume && typeof snap.volume === "number"
        ? clamp(snap.volume, 0, 1)
        : prev.volume;
    const muted =
      !trustingVolume && nativeMute ? snap.muted === true : prev.muted;
    const predicted =
      prev.status === "Playing" && prev.startedAt != null
        ? prev.basePosition + (Date.now() - prev.startedAt) / 1000
        : prev.position;

    // During local-trust window, keep optimistic position & status so the
    // bar / play button do not snap back to a stale server sample.
    const statusOut = trusting ? prev.status : status;
    const nextDuration = duration || prev.duration;
    durationChanged = Math.abs(prev.duration - nextDuration) >= 0.5;
    const posDrift = Math.abs(predicted - serverPosition);
    // Local free-run past the reported end (or short/wrong duration metadata)
    // clamps the seek bar to 100%. Once that happens, server is always
    // "behind" predicted and STALE_BACKWARD would refuse every resync.
    const pastReportedEnd =
      nextDuration > 0 && predicted >= nextDuration - 0.05;
    // Mobile Firefox often delivers a status sample that started before the
    // tab was frozen; applying it rewinds the bar by minutes. Keep the local
    // playing clock when the server is clearly behind, unless a successive
    // sample confirms it (a backward seek in the player window), and not when
    // we have already hit the duration clamp (see pastReportedEnd above).
    const backwardSample: BackwardSample = {
      playerId: id,
      position: serverPosition,
      receivedAt: Date.now(),
    };
    const refuseBackward =
      !trusting &&
      statusOut === "Playing" &&
      prev.startedAt != null &&
      !pastReportedEnd &&
      serverPosition + STALE_BACKWARD_S < predicted &&
      !confirmsBackwardSample(refusedBackwardSample, backwardSample);
    refusedBackwardSample = refuseBackward ? backwardSample : null;

    // Metadata-only changes must not reset the playback clock (that was
    // invalidating seek-bar deps and causing visible jumps every poll).
    const playbackSteady =
      prev.status === statusOut &&
      (statusOut !== "Playing" ||
        (prev.startedAt != null &&
          (trusting || posDrift < 1.25) &&
          !pastReportedEnd));

    let position: number;
    let basePosition: number;
    let startedAt: number | null;
    if (trusting) {
      position = predicted;
      basePosition = prev.basePosition;
      startedAt =
        statusOut === "Playing"
          ? (prev.startedAt ??
            Date.now() -
              Math.max(0, predicted - (prev.basePosition || 0)) * 1000)
          : null;
    } else if (
      // Must re-anchor once we hit the duration ceiling while still playing,
      // otherwise the bar stays at 100% forever.
      statusOut === "Playing" &&
      pastReportedEnd &&
      serverPosition + 0.5 < nextDuration
    ) {
      position = serverPosition;
      basePosition = serverPosition;
      startedAt = Date.now();
    } else if (playbackSteady && statusOut === "Playing" && prev.startedAt != null) {
      // Re-anchor every ~20s so a free-running local clock cannot drift
      // forever or appear frozen after long desktop sessions.
      const anchorAgeS = (Date.now() - prev.startedAt) / 1000;
      if (anchorAgeS >= 20 && posDrift >= 0.35 && posDrift < STALE_BACKWARD_S) {
        position = serverPosition;
        basePosition = serverPosition;
        startedAt = Date.now();
      } else {
        position = predicted;
        basePosition = prev.basePosition;
        startedAt = prev.startedAt;
      }
    } else if (refuseBackward) {
      position = predicted;
      basePosition = prev.basePosition;
      startedAt = prev.startedAt;
    } else if (statusOut === "Playing") {
      position = serverPosition;
      basePosition = serverPosition;
      startedAt = Date.now();
    } else {
      position = serverPosition;
      basePosition = serverPosition;
      startedAt = null;
    }

    const nextTitle = snap.title ?? prev.title;
    const nextArtist = snap.artist ?? prev.artist;
    const same =
      prev.status === statusOut &&
      posDrift < 1.25 &&
      Math.abs(prev.duration - nextDuration) < 0.5 &&
      Math.abs(prev.volume - volume) < 0.01 &&
      prev.nativeMute === nativeMute &&
      prev.muted === muted &&
      prev.thumbnail === nextThumb &&
      prev.title === nextTitle &&
      prev.artist === nextArtist &&
      prev.startedAt === startedAt &&
      prev.basePosition === basePosition;
    if (same) {
      return s.backendOnline ? s : { ...s, backendOnline: true };
    }
    return {
      backendOnline: true,
      players: {
        ...players,
        [id]: {
          ...prev,
          status: statusOut,
          position,
          basePosition,
          startedAt,
          duration: nextDuration,
          volume,
          muted,
          nativeMute,
          title: nextTitle,
          artist: nextArtist,
          thumbnail: nextThumb,
        },
      },
    };
  });
  pollFailures = 0;
  // Streamed chapters are not refetched after every status sample, so a list
  // applied before the new file's duration arrived may have been cut short.
  if (durationChanged && isMpvPlayer(id) && streamHasTopic("chapters")) {
    void usePlayerStore.getState().refreshChapters();
  }
}

type PlaylistPayload = {
  playlist?: unknown[];
  current_item?: string | null;
  autoplay?: boolean;
};

/** Apply the Syncplay playlist and current item, from a poll or the event stream. */
function applyPlaylistPayload(data: PlaylistPayload): void {
  const paths = Array.isArray(data.playlist) ? data.playlist.map(String) : [];
  let serverIndex = 0;
  if (data.current_item) {
    const idx = paths.findIndex((p) => p === data.current_item);
    if (idx >= 0) serverIndex = idx;
  }

  const now = Date.now();
  const trusting =
    playlistIndexTrusted != null && now < playlistIndexTrustUntil;
  // Server caught up to our optimistic pick — drop the hold.
  if (
    playlistIndexTrusted != null &&
    serverIndex === playlistIndexTrusted
  ) {
    clearPlaylistIndexTrust();
  } else if (!trusting && playlistIndexTrusted != null) {
    // Max window expired without confirmation.
    clearPlaylistIndexTrust();
  }

  const stillTrusting =
    playlistIndexTrusted != null && Date.now() < playlistIndexTrustUntil;
  const currentIndex = stillTrusting
    ? clamp(playlistIndexTrusted!, 0, Math.max(0, paths.length - 1))
    : serverIndex;

  const prev = usePlayerStore.getState();
  const pathsEqual =
    prev.playlistPaths.length === paths.length &&
    prev.playlistPaths.every((p, i) => p === paths[i]);
  // Shared server setting — always pick up from playlist poll when present.
  const autoplayUpdate =
    typeof data.autoplay === "boolean" && data.autoplay !== prev.autoplay
      ? { autoplay: data.autoplay }
      : {};

  if (pathsEqual) {
    // Index-only or no-op polls must not rebuild MediaItems.
    if (prev.currentIndex !== currentIndex) {
      usePlayerStore.setState({ currentIndex, backendOnline: true, ...autoplayUpdate });
    } else if (!prev.backendOnline || Object.keys(autoplayUpdate).length) {
      usePlayerStore.setState({ backendOnline: true, ...autoplayUpdate });
    }
    pollFailures = 0;
  } else {
    const playlist = playlistFromPaths(paths, prev.playlist);
    usePlayerStore.setState({
      playlistPaths: paths,
      playlist,
      currentIndex,
      backendOnline: true,
      ...autoplayUpdate,
    });
    void resolvePlaylistTitles();
    void enrichPlaylistWithAniparse();
    pollFailures = 0;
  }
}

type MpvChaptersPayload = Awaited<ReturnType<typeof playerctlApi.mpvChapters>>;

/** Apply an `/api/mpv/chapters` list, from a poll or the event stream. */
function applyChapterListPayload(id: string, data: MpvChaptersPayload): void {
  if (!data.available || !Array.isArray(data.chapters)) {
    usePlayerStore.setState({ chapters: [], chapterIndex: null, chaptersPath: null });
    return;
  }
  const path = typeof data.path === "string" && data.path ? data.path : null;
  const prev = usePlayerStore.getState();
  // New file path → never keep previous episode markers.
  if (path && prev.chaptersPath && path !== prev.chaptersPath) {
    usePlayerStore.setState({ chapters: [], chapterIndex: null, chaptersPath: path });
  }
  const chapters = data.chapters
    .filter((c) => c && typeof c.time === "number" && Number.isFinite(c.time) && c.time >= 0)
    .map((c, i) => ({
      index: typeof c.index === "number" ? c.index : i,
      time: Number(c.time),
      title: c.title ?? null,
    }));
  // Only drop out-of-range markers when duration is trustworthy and chapters
  // would clearly belong to a longer/other file (avoid wiping during load).
  const dur = prev.players[id]?.duration ?? 0;
  const maxT = chapters.reduce((m, c) => Math.max(m, c.time), 0);
  const filtered =
    dur > 30 && maxT > dur + 5
      ? chapters.filter((c) => c.time <= dur + 1.0)
      : chapters;
  const chapterIndex =
    typeof data.chapter === "number" && data.chapter >= 0
      ? data.chapter
      : filtered.length
        ? chapterIndexAt(getDisplayPosition(prev), filtered)
        : null;
  const same =
    prev.chaptersPath === path &&
    prev.chapterIndex === chapterIndex &&
    prev.chapters.length === filtered.length &&
    prev.chapters.every(
      (c, i) =>
        c.time === filtered[i]!.time && c.index === filtered[i]!.index,
    );
  if (!same) usePlayerStore.setState({ chapters: filtered, chapterIndex, chaptersPath: path });
}

export function getDisplayPosition(
  state: Pick<PlayerStoreState, "players" | "selectedPlayer">,
  now = Date.now(),
): number {
  const runtime = state.players[state.selectedPlayer];
  if (!runtime) return 0;
  if (runtime.status !== "Playing") {
    return runtime.position;
  }
  // Playing without a clock base — fall back to last known position (poll should
  // re-anchor on the next status). Avoid appearing frozen at 0 after long runs.
  if (runtime.startedAt == null) {
    return runtime.position || runtime.basePosition || 0;
  }
  const elapsed = (now - runtime.startedAt) / 1000;
  const pos = runtime.basePosition + elapsed;
  if (runtime.duration > 0) return Math.min(runtime.duration, Math.max(0, pos));
  return Math.max(0, pos);
}

export const usePlayerStore = create<PlayerStoreState>((set, get) => ({
  selectedPlayer: persisted.selectedPlayer ?? "mpv",
  availablePlayers: PREFERRED_PLAYERS.slice(),
  playlist: [],
  playlistPaths: [],
  currentIndex: 0,
  skipSeconds: persisted.skipSeconds ?? 10,
  theme: persisted.theme ?? "dark",
  keepAwake: persisted.keepAwake ?? false,
  mediaSessionReady: false,
  mediaSessionEnabled: persisted.mediaSessionEnabled ?? true,
  showRemaining: persisted.showRemaining ?? false,
  backendOnline: true,
  isLocal: false,
  autoplay: false,
  chapters: [],
  chapterIndex: null,
  chaptersPath: null,
  players: Object.fromEntries(
    PLAYERS.map((p) => [p.id, emptyRuntime()]),
  ) as Record<string, PlayerRuntime>,

  selectPlayer: (id) => {
    set((s) => {
      const players = ensureRuntime(s.players, id);
      const runtime = players[id]!;
      return {
        selectedPlayer: id,
        players: {
          ...players,
          [id]: {
            ...runtime,
            thumbnail: runtime.thumbnail ?? playerctlApi.pendingThumb(id),
          },
        },
      };
    });
    persistSettings({ selectedPlayer: id });
    void get().refreshSelected();
  },

  playPause: () => {
    const id = get().selectedPlayer;
    const cur = get().players[id];
    const nextStatus = cur?.status === "Playing" ? "Paused" : "Playing";
    const pos = getDisplayPosition(get());
    grantLocalTrust();
    set((s) => {
      const players = ensureRuntime(s.players, id);
      const r = players[id]!;
      return {
        players: {
          ...players,
          [id]: {
            ...r,
            status: nextStatus,
            position: pos,
            basePosition: pos,
            startedAt: nextStatus === "Playing" ? Date.now() : null,
          },
        },
      };
    });
    void playerctlApi.playPause(id).finally(() => {
      window.setTimeout(() => void get().refreshSelected(), LOCAL_TRUST_MS + 50);
    });
  },

  play: () => {
    const id = get().selectedPlayer;
    const pos = getDisplayPosition(get());
    grantLocalTrust();
    set((s) => {
      const players = ensureRuntime(s.players, id);
      const r = players[id]!;
      return {
        players: {
          ...players,
          [id]: {
            ...r,
            status: "Playing",
            position: pos,
            basePosition: pos,
            startedAt: Date.now(),
          },
        },
      };
    });
    void playerctlApi.play(id).finally(() => {
      window.setTimeout(() => void get().refreshSelected(), LOCAL_TRUST_MS + 50);
    });
  },

  pause: () => {
    const id = get().selectedPlayer;
    const pos = getDisplayPosition(get());
    grantLocalTrust();
    set((s) => {
      const players = ensureRuntime(s.players, id);
      const r = players[id]!;
      return {
        players: {
          ...players,
          [id]: {
            ...r,
            status: "Paused",
            position: pos,
            basePosition: pos,
            startedAt: null,
          },
        },
      };
    });
    void playerctlApi.pause(id).finally(() => {
      window.setTimeout(() => void get().refreshSelected(), LOCAL_TRUST_MS + 50);
    });
  },

  previous: () => {
    const state = get();
    const id = state.selectedPlayer;
    if (id === "mpv" || id.startsWith("mpv")) {
      const chapters = state.chapters;
      if (chapters.length > 0) {
        const pos = getDisplayPosition(state);
        const idx =
          state.chapterIndex != null && state.chapterIndex >= 0
            ? state.chapterIndex
            : chapterIndexAt(pos, chapters);
        if (idx > 0) {
          const target = chapters[idx - 1]!;
          // Optimistic UI first so double-taps can chain without waiting for poll.
          const seq = ++chapterSeekSeq;
          grantLocalTrust(LOCAL_TRUST_MS + 500);
          set((s) => {
            const players = ensureRuntime(s.players, id);
            const r = players[id]!;
            return {
              chapterIndex: target.index,
              players: {
                ...players,
                [id]: {
                  ...r,
                  position: target.time,
                  basePosition: target.time,
                  startedAt: r.status === "Playing" ? Date.now() : null,
                },
              },
            };
          });
          // Absolute chapter index (not delta) so concurrent taps do not race.
          void playerctlApi.mpvSetChapter({ index: target.index }).then(
            (res) => {
              if (seq !== chapterSeekSeq) return;
              applyChapterPayload(res);
              window.setTimeout(
                () => void get().refreshSelected(),
                LOCAL_TRUST_MS + 50,
              );
            },
            () => {
              if (seq !== chapterSeekSeq) return;
              void get().refreshChapters();
            },
          );
          return;
        }
        // First chapter → previous playlist item
      }
      if (state.playlistPaths.length === 0) return;
      const nextIndex =
        state.currentIndex <= 0
          ? state.playlistPaths.length - 1
          : state.currentIndex - 1;
      grantPlaylistIndexTrust(nextIndex);
      set({
        currentIndex: nextIndex,
        selectedPlayer: "mpv",
        chapters: [],
        chapterIndex: null,
        chaptersPath: null,
      });
      void playerctlApi.setSyncplayIndex(nextIndex).finally(() => {
        void get().refreshSelected();
        void get().refreshPlaylist();
        void get().refreshChapters();
      });
      return;
    }
    void playerctlApi.previous(id).then(() => get().refreshSelected());
  },

  next: () => {
    const state = get();
    const id = state.selectedPlayer;
    if (id === "mpv" || id.startsWith("mpv")) {
      const chapters = state.chapters;
      if (chapters.length > 0) {
        const pos = getDisplayPosition(state);
        const idx =
          state.chapterIndex != null && state.chapterIndex >= 0
            ? state.chapterIndex
            : chapterIndexAt(pos, chapters);
        if (idx < chapters.length - 1) {
          const target = chapters[idx + 1]!;
          const seq = ++chapterSeekSeq;
          grantLocalTrust(LOCAL_TRUST_MS + 500);
          set((s) => {
            const players = ensureRuntime(s.players, id);
            const r = players[id]!;
            return {
              chapterIndex: target.index,
              players: {
                ...players,
                [id]: {
                  ...r,
                  position: target.time,
                  basePosition: target.time,
                  startedAt: r.status === "Playing" ? Date.now() : null,
                },
              },
            };
          });
          void playerctlApi.mpvSetChapter({ index: target.index }).then(
            (res) => {
              if (seq !== chapterSeekSeq) return;
              applyChapterPayload(res);
              window.setTimeout(
                () => void get().refreshSelected(),
                LOCAL_TRUST_MS + 50,
              );
            },
            () => {
              if (seq !== chapterSeekSeq) return;
              void get().refreshChapters();
            },
          );
          return;
        }
        // Last chapter → next playlist item
      }
      if (state.playlistPaths.length === 0) return;
      const nextIndex = (state.currentIndex + 1) % state.playlistPaths.length;
      grantPlaylistIndexTrust(nextIndex);
      set({
        currentIndex: nextIndex,
        selectedPlayer: "mpv",
        chapters: [],
        chapterIndex: null,
        chaptersPath: null,
      });
      void playerctlApi.setSyncplayIndex(nextIndex).finally(() => {
        void get().refreshSelected();
        void get().refreshPlaylist();
        void get().refreshChapters();
      });
      return;
    }
    void playerctlApi.next(id).then(() => get().refreshSelected());
  },

  playlistPrevious: () => {
    const state = get();
    const id = state.selectedPlayer;
    if (id === "mpv" || id.startsWith("mpv")) {
      if (state.playlistPaths.length === 0) return;
      const nextIndex =
        state.currentIndex <= 0
          ? state.playlistPaths.length - 1
          : state.currentIndex - 1;
      grantPlaylistIndexTrust(nextIndex);
      set({
        currentIndex: nextIndex,
        selectedPlayer: "mpv",
        chapters: [],
        chapterIndex: null,
        chaptersPath: null,
      });
      void playerctlApi.setSyncplayIndex(nextIndex).finally(() => {
        void get().refreshSelected();
        void get().refreshPlaylist();
        void get().refreshChapters();
      });
      return;
    }
    void playerctlApi.previous(id).then(() => get().refreshSelected());
  },

  playlistNext: () => {
    const state = get();
    const id = state.selectedPlayer;
    if (id === "mpv" || id.startsWith("mpv")) {
      if (state.playlistPaths.length === 0) return;
      const nextIndex = (state.currentIndex + 1) % state.playlistPaths.length;
      grantPlaylistIndexTrust(nextIndex);
      set({
        currentIndex: nextIndex,
        selectedPlayer: "mpv",
        chapters: [],
        chapterIndex: null,
        chaptersPath: null,
      });
      void playerctlApi.setSyncplayIndex(nextIndex).finally(() => {
        void get().refreshSelected();
        void get().refreshPlaylist();
        void get().refreshChapters();
      });
      return;
    }
    void playerctlApi.next(id).then(() => get().refreshSelected());
  },

  seekRelative: (delta) => {
    const id = get().selectedPlayer;
    const cur = getDisplayPosition(get());
    const dur = get().players[id]?.duration ?? 0;
    let next = cur + delta;
    if (dur > 0) next = Math.min(dur, Math.max(0, next));
    else next = Math.max(0, next);
    grantLocalTrust();
    set((s) => {
      const players = ensureRuntime(s.players, id);
      const r = players[id]!;
      return {
        players: {
          ...players,
          [id]: {
            ...r,
            position: next,
            basePosition: next,
            startedAt: r.status === "Playing" ? Date.now() : null,
          },
        },
      };
    });
    void playerctlApi.seek(id, Math.trunc(delta)).finally(() => {
      window.setTimeout(() => void get().refreshSelected(), LOCAL_TRUST_MS + 50);
    });
  },

  seekAbsolute: (seconds) => {
    const id = get().selectedPlayer;
    const dur = get().players[id]?.duration ?? 0;
    let next = Math.max(0, seconds);
    if (dur > 0) next = Math.min(dur, next);
    grantLocalTrust();
    set((s) => {
      const players = ensureRuntime(s.players, id);
      const r = players[id]!;
      return {
        players: {
          ...players,
          [id]: {
            ...r,
            position: next,
            basePosition: next,
            startedAt: r.status === "Playing" ? Date.now() : null,
          },
        },
      };
    });
    void playerctlApi
      .seekAbsolute(id, Math.max(0, Math.floor(next)))
      .finally(() => {
        window.setTimeout(() => void get().refreshSelected(), LOCAL_TRUST_MS + 50);
      });
  },

  setVolume: (value) => {
    const id = get().selectedPlayer;
    const level = clamp(value, 0, 1);
    const before = get().players[id] ?? emptyRuntime();
    // Moving the slider of a natively muted player unmutes it, as in mpv's own OSC.
    const unmute = before.nativeMute && before.muted && level > 0;
    grantVolumeTrust();
    set((s) => {
      const players = ensureRuntime(s.players, id);
      const runtime = players[id]!;
      return {
        players: {
          ...players,
          [id]: {
            ...runtime,
            volume: level,
            muted: runtime.nativeMute ? runtime.muted && !unmute : level <= 0,
            volumeBeforeMute: level > 0 ? level : runtime.volumeBeforeMute,
          },
        },
      };
    });
    void playerctlApi.setVolume(id, level);
    if (unmute) void playerctlApi.setMute(id, false);
  },

  toggleMute: () => {
    const state = get();
    const id = state.selectedPlayer;
    const runtime = state.players[id] ?? emptyRuntime();
    if (runtime.nativeMute) {
      const muted = !runtime.muted;
      grantVolumeTrust();
      set((s) => {
        const players = ensureRuntime(s.players, id);
        return { players: { ...players, [id]: { ...players[id]!, muted } } };
      });
      void playerctlApi
        .setMute(id, muted)
        .catch(() => undefined)
        .finally(() => void get().refreshSelected());
      return;
    }
    if (runtime.muted || runtime.volume <= 0) {
      const restore = runtime.volumeBeforeMute > 0 ? runtime.volumeBeforeMute : 0.7;
      get().setVolume(restore);
    } else {
      grantVolumeTrust();
      set((s) => {
        const players = ensureRuntime(s.players, id);
        const r = players[id]!;
        return {
          players: {
            ...players,
            [id]: { ...r, muted: true, volumeBeforeMute: r.volume },
          },
        };
      });
      void playerctlApi.setVolume(id, 0);
    }
  },

  setPlaylistIndex: (index) => {
    const state = get();
    if (state.playlistPaths.length === 0) return;
    const nextIndex = clamp(index, 0, state.playlistPaths.length - 1);
    grantPlaylistIndexTrust(nextIndex);
    set({
      currentIndex: nextIndex,
      selectedPlayer: "mpv",
      chapters: [],
      chapterIndex: null,
      chaptersPath: null,
    });
    void playerctlApi.setSyncplayIndex(nextIndex).finally(() => {
      void get().refreshSelected();
      void get().refreshPlaylist();
      void get().refreshChapters();
    });
  },

  reorderPlaylist: (from, to) => {
    const state = get();
    if (
      from === to ||
      from < 0 ||
      to < 0 ||
      from >= state.playlistPaths.length ||
      to >= state.playlistPaths.length
    ) {
      return;
    }
    const paths = [...state.playlistPaths];
    const items = [...state.playlist];
    const [movedPath] = paths.splice(from, 1);
    const [movedItem] = items.splice(from, 1);
    if (movedPath == null || movedItem == null) return;
    paths.splice(to, 0, movedPath);
    items.splice(to, 0, movedItem);
    let currentIndex = state.currentIndex;
    if (currentIndex === from) currentIndex = to;
    else if (from < currentIndex && to >= currentIndex) currentIndex -= 1;
    else if (from > currentIndex && to <= currentIndex) currentIndex += 1;
    // Keep existing MediaItem objects (aniparse titles, episode labels, …)
    set({ playlistPaths: paths, playlist: items, currentIndex });
    void playerctlApi.applySyncplayPlaylistOps([
      { op: "move_paths", paths: [movedPath], to },
    ]);
  },

  playNext: (id) => {
    const state = get();
    const from = state.playlist.findIndex((item) => item.id === id);
    if (from < 0 || from === state.currentIndex) return;

    const sep = findUppermostSeparatorIndex(
      state.playlistPaths,
      new Set([from]),
    );
    let to: number;
    // Separator only applies to rows at/below it. Rows already above get true
    // play-next (insert after the playing item).
    if (sep >= 0 && from >= sep) {
      // reorderPlaylist splices out `from` first, then inserts at `to`.
      // After removal the separator sits at sep-1 when from < sep, else sep.
      to = from < sep ? sep - 1 : sep;
    } else {
      to =
        from < state.currentIndex ? state.currentIndex : state.currentIndex + 1;
    }
    if (from === to) return;
    get().reorderPlaylist(from, to);
  },

  moveToEnd: (id) => {
    const state = get();
    const from = state.playlist.findIndex((item) => item.id === id);
    if (from < 0) return;
    const to = state.playlistPaths.length - 1;
    if (from === to) return;
    get().reorderPlaylist(from, to);
  },

  playNextMany: (ids) => {
    const state = get();
    if (ids.length === 0 || state.playlistPaths.length === 0) return;
    const idSet = new Set(ids);
    const currentId = state.playlist[state.currentIndex]?.id;
    // Keep playlist order among selected; skip the currently playing row.
    const moving: { path: string; item: MediaItem }[] = [];
    const rest: { path: string; item: MediaItem }[] = [];
    for (let i = 0; i < state.playlist.length; i++) {
      const item = state.playlist[i]!;
      const path = state.playlistPaths[i]!;
      if (idSet.has(item.id) && item.id !== currentId) {
        moving.push({ path, item });
      } else {
        rest.push({ path, item });
      }
    }
    if (moving.length === 0) return;

    // Queue above separator only if at least one moved row was at/below it.
    // If every selection was already above the separator, true play-next.
    const origIndices = state.playlist
      .map((item, i) => (idSet.has(item.id) && item.id !== currentId ? i : -1))
      .filter((i) => i >= 0);
    const sepOrig = findUppermostSeparatorIndex(
      state.playlistPaths,
      new Set(origIndices),
    );
    const anyBelowSep =
      sepOrig >= 0 && origIndices.some((i) => i >= sepOrig);

    let insertAt = -1;
    if (anyBelowSep) {
      for (let i = 0; i < rest.length; i++) {
        if (isPlaylistSeparator(rest[i]!.path)) {
          insertAt = i;
          break;
        }
      }
    }
    if (insertAt < 0) {
      const playIdx = rest.findIndex((r) => r.item.id === currentId);
      insertAt = playIdx >= 0 ? playIdx + 1 : 0;
    }

    const merged = [
      ...rest.slice(0, insertAt),
      ...moving,
      ...rest.slice(insertAt),
    ];
    const paths = merged.map((m) => m.path);
    const playlist = merged.map((m) => m.item);
    const currentIndex = Math.max(
      0,
      playlist.findIndex((item) => item.id === currentId),
    );
    set({ playlistPaths: paths, playlist, currentIndex });
    void playerctlApi.applySyncplayPlaylistOps([
      { op: "move_paths", paths: moving.map((m) => m.path), to: insertAt },
    ]);
  },

  moveToEndMany: (ids) => {
    const state = get();
    if (ids.length === 0 || state.playlistPaths.length === 0) return;
    const idSet = new Set(ids);
    const currentId = state.playlist[state.currentIndex]?.id;
    const kept: { path: string; item: MediaItem }[] = [];
    const moving: { path: string; item: MediaItem }[] = [];
    for (let i = 0; i < state.playlist.length; i++) {
      const item = state.playlist[i]!;
      const path = state.playlistPaths[i]!;
      if (idSet.has(item.id)) moving.push({ path, item });
      else kept.push({ path, item });
    }
    if (moving.length === 0) return;
    const merged = [...kept, ...moving];
    const paths = merged.map((m) => m.path);
    const playlist = merged.map((m) => m.item);
    const currentIndex = Math.max(
      0,
      playlist.findIndex((item) => item.id === currentId),
    );
    set({ playlistPaths: paths, playlist, currentIndex });
    void playerctlApi.applySyncplayPlaylistOps([
      { op: "move_paths", paths: moving.map((m) => m.path), to: kept.length },
    ]);
  },

  reorderMany: (ids, to) => {
    const state = get();
    if (ids.length === 0 || state.playlistPaths.length === 0) return;
    const idSet = new Set(ids);
    const currentId = state.playlist[state.currentIndex]?.id;
    const kept: { path: string; item: MediaItem }[] = [];
    const moving: { path: string; item: MediaItem }[] = [];
    for (let i = 0; i < state.playlist.length; i++) {
      const item = state.playlist[i]!;
      const path = state.playlistPaths[i]!;
      if (idSet.has(item.id)) moving.push({ path, item });
      else kept.push({ path, item });
    }
    if (moving.length === 0) return;
    const insertAt = clamp(to, 0, kept.length);
    const merged = [
      ...kept.slice(0, insertAt),
      ...moving,
      ...kept.slice(insertAt),
    ];
    const same =
      merged.length === state.playlist.length &&
      merged.every((m, i) => m.item.id === state.playlist[i]?.id);
    if (same) return;
    const paths = merged.map((m) => m.path);
    const playlist = merged.map((m) => m.item);
    const currentIndex = Math.max(
      0,
      playlist.findIndex((item) => item.id === currentId),
    );
    set({ playlistPaths: paths, playlist, currentIndex });
    void playerctlApi.applySyncplayPlaylistOps([
      { op: "move_paths", paths: moving.map((m) => m.path), to: insertAt },
    ]);
  },

  moveWithSections: (ids, to) => {
    const state = get();
    const idSet = new Set(ids);
    const moving = new Set<number>();
    state.playlist.forEach((item, index) => {
      if (idSet.has(item.id)) moving.add(index);
    });
    if (moving.size === 0) return;
    const order = moveWithSections(state.playlistPaths, moving, to);
    if (order.every((e, i) => e === i)) return;
    const currentId = state.playlist[state.currentIndex]?.id;
    const paths = order.map((e) => (typeof e === "number" ? state.playlistPaths[e]! : e));
    const playlist = order.map((e) =>
      typeof e === "number" ? state.playlist[e]! : pathToMediaItem(e),
    );
    const currentIndex = Math.max(
      0,
      playlist.findIndex((item) => item.id === currentId),
    );
    set({ playlistPaths: paths, playlist, currentIndex });
    void playerctlApi.setSyncplayPlaylist(paths);
  },

  insertSection: (name, ids, at) => {
    const state = get();
    if (!name.trim()) return false;
    const idSet = new Set(ids);
    const selected = new Set<number>();
    state.playlist.forEach((item, index) => {
      if (idSet.has(item.id)) selected.add(index);
    });
    const order = wrapInSection(state.playlistPaths, selected, name, at);
    if (!order) return false;
    const currentId = state.playlist[state.currentIndex]?.id;
    const paths = order.map((e) => (typeof e === "number" ? state.playlistPaths[e]! : e));
    const playlist = order.map((e) =>
      typeof e === "number" ? state.playlist[e]! : pathToMediaItem(e),
    );
    const currentIndex = Math.max(
      0,
      playlist.findIndex((item) => item.id === currentId),
    );
    set({ playlistPaths: paths, playlist, currentIndex });
    void playerctlApi.setSyncplayPlaylist(paths);
    return true;
  },

  removeMany: (ids) => {
    const state = get();
    if (ids.length === 0) return;
    const idSet = new Set(ids);
    // A removed section start takes its closing marker along.
    for (const [end, start] of sectionEnds(state.playlistPaths)) {
      if (idSet.has(state.playlist[start]!.id)) idSet.add(state.playlist[end]!.id);
    }
    const keptPaths: string[] = [];
    const keptItems: MediaItem[] = [];
    let removedBeforeCurrent = 0;
    let currentRemoved = false;
    for (let i = 0; i < state.playlist.length; i++) {
      const item = state.playlist[i]!;
      if (idSet.has(item.id)) {
        if (i < state.currentIndex) removedBeforeCurrent += 1;
        if (i === state.currentIndex) currentRemoved = true;
        aniparseDone.delete(item.source);
        continue;
      }
      keptPaths.push(state.playlistPaths[i]!);
      keptItems.push(item);
    }
    if (keptPaths.length === state.playlistPaths.length) return;
    let currentIndex = state.currentIndex - removedBeforeCurrent;
    if (keptPaths.length === 0) currentIndex = 0;
    else if (currentRemoved) {
      currentIndex = Math.min(currentIndex, keptPaths.length - 1);
    } else {
      currentIndex = clamp(currentIndex, 0, keptPaths.length - 1);
    }
    const removedPaths = state.playlistPaths.filter((_, i) =>
      idSet.has(state.playlist[i]!.id),
    );
    grantPlaylistIndexTrust(currentIndex);
    set({
      playlistPaths: keptPaths,
      playlist: keptItems,
      currentIndex,
    });
    void playerctlApi.applySyncplayPlaylistOps([
      { op: "remove", paths: removedPaths },
    ]);
  },

  addToPlaylist: (input) => {
    const trimmed = input.trim();
    if (!trimmed) return null;
    const state = get();
    // YouTube etc. all share pathname "/watch" → mediaBasename is useless for URLs.
    // Network/URL entries: exact string match only. Local files: basename match.
    const incomingIsUrl =
      isResolvableVideoUrl(trimmed) || isNetworkMediaPath(trimmed);
    const base = mediaBasename(trimmed) || trimmed;
    const dup = state.playlistPaths.some((p) => {
      if (p === trimmed) return true;
      if (incomingIsUrl) return false;
      if (isResolvableVideoUrl(p) || isNetworkMediaPath(p)) return false;
      const pb = mediaBasename(p) || p;
      return pb === base;
    });
    if (dup) return null;
    const paths = [...state.playlistPaths, trimmed];
    // Preserve aniparse / yt-dlp titles on existing rows
    const playlist = mergeResolvedTitles(
      paths.map((p, i) => pathToMediaItem(p, i)),
      state.playlist,
    );
    const item = playlist[playlist.length - 1]!;
    set({ playlistPaths: paths, playlist });
    void playerctlApi.applySyncplayPlaylistOps([
      { op: "add", paths: [trimmed] },
    ]);
    void resolvePlaylistTitles();
    void enrichPlaylistWithAniparse();
    return item;
  },


  insertIntoPlaylist: (index, input) => {
    const trimmed = input.trim();
    if (!trimmed) return null;
    const state = get();
    const incomingIsUrl =
      isResolvableVideoUrl(trimmed) || isNetworkMediaPath(trimmed);
    const base = mediaBasename(trimmed) || trimmed;
    const dup = state.playlistPaths.some((p) => {
      if (p === trimmed) return true;
      if (incomingIsUrl) return false;
      if (isResolvableVideoUrl(p) || isNetworkMediaPath(p)) return false;
      const pb = mediaBasename(p) || p;
      return pb === base;
    });
    if (dup) return null;
    const at = Math.max(0, Math.min(index, state.playlistPaths.length));
    const paths = [
      ...state.playlistPaths.slice(0, at),
      trimmed,
      ...state.playlistPaths.slice(at),
    ];
    const playlist = mergeResolvedTitles(
      paths.map((p, i) => pathToMediaItem(p, i)),
      state.playlist,
    );
    const item = playlist[at]!;
    set({ playlistPaths: paths, playlist });
    void playerctlApi.setSyncplayPlaylist(paths);
    void resolvePlaylistTitles();
    void enrichPlaylistWithAniparse();
    return item;
  },

  updatePlaylistItem: (id, nextRaw) => {
    const state = get();
    const index = state.playlist.findIndex((item) => item.id === id);
    if (index < 0) return;
    const trimmed = nextRaw.trim();
    if (!trimmed) {
      get().removeFromPlaylist(id);
      return;
    }
    const paths = [...state.playlistPaths];
    paths[index] = trimmed;
    const playlist = mergeResolvedTitles(
      paths.map((p, i) => pathToMediaItem(p, i)),
      state.playlist,
    );
    // Edited row must re-parse
    const prevPath = state.playlistPaths[index]!;
    aniparseDone.delete(trimmed);
    aniparseDone.delete(prevPath);
    set({ playlistPaths: paths, playlist });
    void playerctlApi.applySyncplayPlaylistOps([
      { op: "replace", old: prevPath, new: trimmed },
    ]);
    void resolvePlaylistTitles();
    void enrichPlaylistWithAniparse();
  },

  renameSection: (id, name) => {
    const state = get();
    const start = state.playlist.findIndex((item) => item.id === id);
    if (start < 0 || !sanitizeSectionName(name)) return false;
    if (parsePlaylistMarker(state.playlistPaths[start]!)?.kind !== "section") return false;
    const ends = [...sectionEnds(state.playlistPaths)]
      .filter(([, s]) => s === start)
      .map(([end]) => end);
    const paths = [...state.playlistPaths];
    const ops: { op: "replace"; old: string; new: string }[] = [];
    for (const index of [start, ...ends]) {
      const next = renameSectionMarker(paths[index]!, name);
      if (next === paths[index]) continue;
      ops.push({ op: "replace", old: paths[index]!, new: next });
      paths[index] = next;
    }
    if (ops.length === 0) return false;
    const playlist = mergeResolvedTitles(
      paths.map((p, i) => pathToMediaItem(p, i)),
      state.playlist,
    );
    set({ playlistPaths: paths, playlist });
    void playerctlApi.applySyncplayPlaylistOps(ops);
    return true;
  },

  removeFromPlaylist: (id) => {
    const state = get();
    const index = state.playlist.findIndex((item) => item.id === id);
    if (index < 0) return;
    if ([...sectionEnds(state.playlistPaths).values()].includes(index)) {
      get().removeMany([id]);
      return;
    }
    const removed = state.playlist[index];
    const paths = state.playlistPaths.filter((_, i) => i !== index);
    // Keep remaining MediaItems as-is (do not rebuild via pathToMediaItem)
    const playlist = state.playlist.filter((_, i) => i !== index);
    let currentIndex = state.currentIndex;
    if (paths.length === 0) currentIndex = 0;
    else if (index < currentIndex) currentIndex -= 1;
    else if (index === currentIndex) currentIndex = Math.min(currentIndex, paths.length - 1);
    if (removed) aniparseDone.delete(removed.source);
    // Hold the rebound index until the server rebinds current-by-path.
    grantPlaylistIndexTrust(currentIndex);
    set({ playlistPaths: paths, playlist, currentIndex });
    const removedPath = removed?.source ?? state.playlistPaths[index];
    if (removedPath) {
      void playerctlApi.applySyncplayPlaylistOps([
        { op: "remove", paths: [removedPath] },
      ]);
    }
  },

  setSkipSeconds: (value) => {
    set({ skipSeconds: value });
    persistSettings({ skipSeconds: value });
  },
  setTheme: (theme) => {
    set({ theme });
    persistSettings({ theme });
  },
  setKeepAwake: (value) => {
    set({ keepAwake: value });
    persistSettings({ keepAwake: value });
  },
  toggleRemaining: () =>
    set((s) => {
      const showRemaining = !s.showRemaining;
      persistSettings({ showRemaining });
      return { showRemaining };
    }),
  setMediaSessionReady: (value) => set({ mediaSessionReady: value }),
  setMediaSessionEnabled: (value) => {
    set({
      mediaSessionEnabled: value,
      mediaSessionReady: value ? get().mediaSessionReady : false,
    });
    persistSettings({ mediaSessionEnabled: value });
  },

  setAutoplay: (value) => {
    const next = Boolean(value);
    const prev = get().autoplay;
    if (next === prev) return;
    // Optimistic — playlist polls will reconcile; revert on hard failure.
    set({ autoplay: next });
    void playerctlApi.setSyncplayAutoplay(next).then(
      (res) => {
        if (res && typeof res.autoplay === "boolean") {
          set({ autoplay: res.autoplay });
        }
      },
      () => {
        set({ autoplay: prev });
      },
    );
  },

  refreshChapters: async () => {
    const id = get().selectedPlayer;
    if (!(id === "mpv" || id.startsWith("mpv"))) {
      if (get().chapters.length || get().chapterIndex != null || get().chaptersPath) {
        set({ chapters: [], chapterIndex: null, chaptersPath: null });
      }
      return;
    }
    try {
      const data = await playerctlApi.mpvChapters();
      applyChapterListPayload(id, data);
    } catch {
      // Keep last good list on transient IPC blips — only clear when reported unavailable.
    }
  },

  refreshPlayers: async () => {
    if (playersInFlight) return;
    playersInFlight = true;
    try {
      const list = await playerctlApi.players();
      const all = (Array.isArray(list) ? list : [])
        .map((n) => String(n).trim())
        .filter(Boolean);
      // Drop dormant MPRIS stubs ("No player could handle this command") and
      // this page’s media-session instance (album "PlayerCTL Remote").
      const names = await filterReachablePlayers(all);
      set((s) => {
        let players = { ...s.players };
        for (const name of names) players = ensureRuntime(players, name);
        const selected = pickSelectedPlayer(names, s.selectedPlayer);
        if (selected !== s.selectedPlayer) {
          persistSettings({ selectedPlayer: selected });
        }
        return {
          availablePlayers: names.length ? names : PREFERRED_PLAYERS.slice(),
          selectedPlayer: selected,
          players,
          backendOnline: true,
        };
      });
      pollFailures = 0;
    } catch {
      pollFailures += 1;
      if (pollFailures >= 3) set({ backendOnline: false });
    } finally {
      playersInFlight = false;
    }
  },

  refreshPlaylist: async () => {
    if (playlistInFlight) return;
    playlistInFlight = true;
    try {
      const [pl, cur] = await Promise.all([
        playerctlApi.syncplayPlaylist(),
        playerctlApi.syncplayCurrent(),
      ]);
      applyPlaylistPayload({
        playlist: pl.playlist,
        current_item: cur.current_item,
        autoplay: pl.autoplay,
      });
    } catch {
      pollFailures += 1;
      if (pollFailures >= 3) set({ backendOnline: false });
    } finally {
      playlistInFlight = false;
    }
  },

  refreshSelected: async () => {
    if (pollInFlight) {
      // Seek/play used to call refresh while a poll was in-flight → silent no-op
      // and multi-second visual lag until the next interval tick.
      pendingRefreshSelected = true;
      return;
    }
    pollInFlight = true;
    const id = get().selectedPlayer;
    const seq = ++statusPollSeq;
    try {
      const snap = await playerctlApi.status(id);
      // Tab was backgrounded / a newer poll started — drop this sample.
      if (seq !== statusPollSeq) {
        return;
      }
      if (looksLikeOurMediaSession(snap)) {
        pollInFlight = false;
        void get().refreshPlayers();
        return;
      }
      applyStatusPayload(id, snap);
      // Keep chapter markers in lockstep with the playing file (title/path).
      if (isMpvPlayer(id) && !streamHasTopic("chapters")) {
        void get().refreshChapters();
      }
    } catch {
      notePollFailure();
    } finally {
      pollInFlight = false;
      if (pendingRefreshSelected) {
        pendingRefreshSelected = false;
        void get().refreshSelected();
      }
    }
  },

  tick: () => {
    // Intentionally empty — position is derived in the seek bar via getDisplayPosition.
  },

}));

function applyStreamStatus(data: unknown): void {
  const id = usePlayerStore.getState().selectedPlayer;
  if (!isMpvPlayer(id)) return;
  const snap = data as PlayerStatus & { available?: boolean };
  // The status poll gets a 400 when mpv is unavailable; count it the same way.
  if (snap.available === false) {
    notePollFailure();
    return;
  }
  // A status poll still in flight carries an older sample than this event.
  statusPollSeq += 1;
  applyStatusPayload(id, snap);
}

function applyStreamTopic(topic: StreamTopic, data: unknown): void {
  if (!data) return;
  switch (topic) {
    case "status":
      applyStreamStatus(data);
      break;
    case "playlist":
      applyPlaylistPayload(data as PlaylistPayload);
      break;
    case "chapters": {
      const id = usePlayerStore.getState().selectedPlayer;
      if (isMpvPlayer(id)) applyChapterListPayload(id, data as MpvChaptersPayload);
      break;
    }
  }
}

let backendSyncUsers = 0;
let stopBackendSync: (() => void) | null = null;

/**
 * Start backend polling and the event stream; returns the matching stop function.
 * Reference counted, so that several shells (or StrictMode re-mounts) share one sync.
 */
export function startPlayerBackendSync(): () => void {
  backendSyncUsers += 1;
  if (backendSyncUsers === 1) stopBackendSync = runPlayerBackendSync();
  let released = false;
  return () => {
    if (released) return;
    released = true;
    backendSyncUsers -= 1;
    if (backendSyncUsers > 0) return;
    stopBackendSync?.();
    stopBackendSync = null;
  };
}

type Poll = { run: () => void; timer: number; ms: number };

function newPoll(run: () => void): Poll {
  return { run, timer: 0, ms: 0 };
}

/** Run `poll` every `ms` (0 = stopped); an unchanged interval keeps its phase. */
function setPollInterval(poll: Poll, ms: number): void {
  if (poll.ms === ms) return;
  window.clearInterval(poll.timer);
  poll.timer = ms > 0 ? window.setInterval(poll.run, ms) : 0;
  poll.ms = ms;
}

const RESUME_TRUST_MS = 2500;

function runPlayerBackendSync(): () => void {
  refreshClientDeviceHint();

  const store = usePlayerStore.getState();
  void playerctlApi.capabilities().then(
    (c) => {
      if (typeof c?.local === "boolean") {
        usePlayerStore.setState({ isLocal: c.local });
      }
    },
    () => {},
  );
  void store.refreshPlayers();
  void store.refreshSelected();
  void store.refreshPlaylist();
  void store.refreshChapters();

  const getState = usePlayerStore.getState;
  const statusPoll = newPoll(() => void getState().refreshSelected());
  const playlistPoll = newPoll(() => void getState().refreshPlaylist());
  const playersPoll = newPoll(() => void getState().refreshPlayers());
  const chaptersPoll = newPoll(() => void getState().refreshChapters());

  const isHidden = () =>
    typeof document !== "undefined" && document.visibilityState === "hidden";

  // Polls of streamed topics stop while the stream is open; status keeps a
  // slow poll so that drift no event reports still re-anchors the clock.
  const retimePolls = () => {
    // Hidden tabs: no polling (saves CPU/battery; resume refreshes immediately)
    const visible = !isHidden();
    const polled = (topic: StreamTopic) => visible && !streamHasTopic(topic);
    const statusStreamed =
      streamHasTopic("status") && isMpvPlayer(getState().selectedPlayer);
    setPollInterval(statusPoll, !visible ? 0 : statusStreamed ? 30_000 : 3000);
    setPollInterval(playlistPoll, polled("playlist") ? 12_000 : 0);
    setPollInterval(playersPoll, visible ? 60_000 : 0);
    setPollInterval(chaptersPoll, polled("chapters") ? 4000 : 0);
  };

  let closeStream: (() => void) | null = null;

  const openStream = () => {
    if (closeStream || isHidden()) return;
    closeStream = openEventStream({
      url: eventsUrl(),
      onTopic: applyStreamTopic,
      onOpenChange: retimePolls,
    });
  };

  const stopStream = () => {
    const close = closeStream;
    closeStream = null;
    close?.();
  };

  openStream();
  retimePolls();

  const unsubscribeSelection = usePlayerStore.subscribe((state, prev) => {
    if (state.selectedPlayer === prev.selectedPlayer) return;
    retimePolls();
    // The chapter poll that would pick up the new player is off while streamed.
    if (streamHasTopic("chapters")) void state.refreshChapters();
    // refreshPlayers() switches players without fetching a sample, and the
    // slowed status poll would leave the new runtime stale for up to 30s.
    // Deferred, so that a refreshSelected() started by selectPlayer() wins.
    if (streamHasTopic("status") && isMpvPlayer(state.selectedPlayer)) {
      const seqAtChange = statusPollSeq;
      queueMicrotask(() => {
        if (statusPollSeq === seqAtChange) void getState().refreshSelected();
      });
    }
  });

  let resumeRefreshTimer = 0;

  const onVisibility = () => {
    window.clearTimeout(resumeRefreshTimer);
    if (document.visibilityState === "visible") {
      // Invalidate any status response that was in flight while frozen.
      statusPollSeq += 1;
      // Hold the local playing clock briefly so the first post-resume poll
      // cannot snap the bar backward (common on mobile Firefox).
      grantLocalTrust(RESUME_TRUST_MS);
      const s = usePlayerStore.getState();
      void s.refreshSelected();
      void s.refreshPlaylist();
      void s.refreshChapters();
      openStream();
      retimePolls();
      // Samples landing inside the trust window keep the pre-hide clock, and a
      // streamed status is otherwise only polled every 30s.
      resumeRefreshTimer = window.setTimeout(
        () => void getState().refreshSelected(),
        RESUME_TRUST_MS + 50,
      );
    } else {
      stopStream();
      retimePolls();
      // Drop in-flight status so a delayed reply cannot apply after resume.
      statusPollSeq += 1;
      pollInFlight = false;
      pendingRefreshSelected = false;
    }
  };
  document.addEventListener("visibilitychange", onVisibility);

  return () => {
    document.removeEventListener("visibilitychange", onVisibility);
    window.clearTimeout(resumeRefreshTimer);
    unsubscribeSelection();
    stopStream();
    for (const poll of [statusPoll, playlistPoll, playersPoll, chaptersPoll]) {
      window.clearInterval(poll.timer);
    }
  };
}
