/** Shared formatting helpers for the player UI. */

export function clamp(n: number, min: number, max: number) {
  return Math.min(max, Math.max(min, n));
}

export function formatFileSize(bytes: number) {
  const mib = bytes / 1024 ** 2;
  return mib < 1024 ? `${Math.round(mib)} MiB` : `${(mib / 1024).toFixed(2)} GiB`;
}

export function formatTime(totalSeconds: number) {
  if (!Number.isFinite(totalSeconds) || totalSeconds < 0) return "0:00";
  const s = Math.floor(totalSeconds % 60);
  const m = Math.floor(totalSeconds / 60) % 60;
  const h = Math.floor(totalSeconds / 3600);
  if (h > 0) {
    return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }
  return `${m}:${String(s).padStart(2, "0")}`;
}

const MEDIA_EXT =
  /\.(mkv|mp4|webm|avi|mov|m4v|wmv|flv|ts|m2ts|mpg|mpeg|mp3|flac|m4a|aac|ogg|opus|wav)(\?.*)?$/i;

/**
 * Hosts we will ask the server to resolve via yt-dlp.
 * Keep in sync with resolve_title.py ALLOWED_HOST_SUFFIXES.
 */
export const RESOLVABLE_HOST_RULES: { match: (host: string) => boolean; label: string }[] = [
  {
    match: (h) =>
      h === "youtube.com" ||
      h === "m.youtube.com" ||
      h === "music.youtube.com" ||
      h === "youtube-nocookie.com" ||
      h === "youtu.be",
    label: "YouTube",
  },
  {
    match: (h) => h === "vimeo.com" || h.endsWith(".vimeo.com"),
    label: "Vimeo",
  },
  {
    match: (h) => h === "x.com" || h === "twitter.com" || h === "mobile.twitter.com",
    label: "X",
  },
  {
    match: (h) =>
      h === "reddit.com" ||
      h === "www.reddit.com" ||
      h === "old.reddit.com" ||
      h === "v.redd.it" ||
      h.endsWith(".reddit.com"),
    label: "Reddit",
  },
];

export function hostnameOf(input: string): string | null {
  try {
    return new URL(input.trim()).hostname.replace(/^www\./i, "").toLowerCase();
  } catch {
    return null;
  }
}

export function isResolvableVideoUrl(input: string): boolean {
  const raw = input.trim();
  if (!/^https?:\/\//i.test(raw)) return false;
  try {
    const u = new URL(raw);
    if (u.protocol !== "http:" && u.protocol !== "https:") return false;
    const host = u.hostname.replace(/^www\./i, "").toLowerCase();
    return RESOLVABLE_HOST_RULES.some((r) => r.match(host));
  } catch {
    return false;
  }
}

export function platformLabel(input: string): string | undefined {
  const host = hostnameOf(input);
  if (!host) return undefined;
  return RESOLVABLE_HOST_RULES.find((r) => r.match(host))?.label;
}

/**
 * Pull a season/episode token out of a release-style filename.
 * Title stays the full basename; this is only for the second line.
 */
export function formatEpisodeLabel(n: number): string {
  // Always EP08-style (zero-padded), independent of source formatting.
  return `EP${String(n).padStart(2, "0")}`;
}

/**
 * Pull an episode number from a release-style filename.
 * Intentionally imperfect — anime naming is chaotic. Prefer clear patterns;
 * skip resolution/hash-looking tokens. Does not use anitopy/trackma.
 */
export function extractEpisode(name: string): string | undefined {
  // Drop extension so trailing patterns are easier
  const s = name.replace(MEDIA_EXT, "");

  // S01E09 / s1e9 / S01.E09
  let m = s.match(/\b[Ss](\d{1,2})[.\s_-]?[Ee](\d{1,3})\b/);
  if (m) return formatEpisodeLabel(Number(m[2]));

  // 1x09 / 12x03 — not channel layouts like 2.0x2 / AC3x2
  m = s.match(/(?<![\d.])\b([1-9]\d?)x(\d{1,3})\b/i);
  if (m) {
    const season = Number(m[1]);
    const ep = Number(m[2]);
    if (season >= 1 && season <= 40 && ep >= 1 && ep <= 999) {
      return formatEpisodeLabel(ep);
    }
  }

  // Episode 9 / Ep09 / EP 09 / E09
  m = s.match(/\b(?:Episodes?|EP|Ep|E)\s*0*(\d{1,3})\b/i);
  if (m) return formatEpisodeLabel(Number(m[1]));

  // " - 04 - Title" / " - 04 -" / " - 04 (" (very common fansub style)
  m = s.match(/[-–—]\s*(\d{1,3})\s*[-–—]/);
  if (m) {
    const n = Number(m[1]);
    if (n >= 1 && n <= 1899) return formatEpisodeLabel(n);
  }
  m = s.match(/[-–—]\s*(\d{1,3})\s*[(\[]/);
  if (m) {
    const n = Number(m[1]);
    if (n >= 1 && n <= 1899) return formatEpisodeLabel(n);
  }
  // " - 04 END (" / " - 12 Final ("
  m = s.match(/[-–—]\s*(\d{1,3})\s+(?:END|Final|FIN)\b/i);
  if (m) {
    const n = Number(m[1]);
    if (n >= 1 && n <= 1899) return formatEpisodeLabel(n);
  }

  // Underscore/dot fansubs: _05_ or -05- not part of a long hex hash
  m = s.match(/(?:^|[\s[(])[_.,-]+(\d{2,3})[_.,-]+(?:[\s\])-]|$)/);
  if (m) {
    const n = Number(m[1]);
    if (n >= 1 && n <= 999) return formatEpisodeLabel(n);
  }

  // "Show 07v2" / "Show_07v2" (versioned episode, not 1080p)
  m = s.match(/(?:^|[\s._-])(\d{1,3})v\d{1,2}(?:[\s._\-[]|$)/i);
  if (m) {
    const n = Number(m[1]);
    if (n >= 1 && n <= 999) return formatEpisodeLabel(n);
  }

  // "Show 05 (1280x720…)" or "Show 05 [480p]" — number before bracket tag
  m = s.match(/(?:^|[\s._-])(\d{1,3})(?=\s*[[(])/);
  if (m) {
    const n = Number(m[1]);
    // reject typical resolutions mistaken as episode
    if (n >= 1 && n <= 999 && n !== 480 && n !== 720 && n !== 1080 && n !== 2160) {
      return formatEpisodeLabel(n);
    }
  }

  // Coalgirls-style: _Phantom_-_…_05_(1280x720
  m = s.match(/_(\d{2,3})_(?=[[(])/);
  if (m) {
    const n = Number(m[1]);
    if (n >= 1 && n <= 999) return formatEpisodeLabel(n);
  }

  return undefined;
}

export function extractYear(name: string): string | undefined {
  // Prefer (2010) or [2010]; avoid matching resolution like 1080
  const paren = name.match(/[([]((?:19|20)\d{2})[)\]]/);
  if (paren) return paren[1];
  // Bare year only if clearly bounded (not part of 1080p / 2160p)
  const bare = name.match(/(?:^|[^\d])((?:19|20)\d{2})(?=[^\d]|$)/);
  if (bare && !/1080|2160|480|720/.test(bare[0]!)) {
    // reject if it's clearly a resolution fragment
    const y = bare[1]!;
    if (y === "1080" || y === "2160") return undefined;
    return y;
  }
  return undefined;
}

/** Secondary-line bits when there is no stronger signal (e.g. URL host). */
export function formatFileMetaLine(opts: { episode?: string; year?: string }): string | undefined {
  const parts = [opts.episode, opts.year].filter(Boolean);
  return parts.length ? parts.join(" · ") : undefined;
}

export type ParsedMedia = {
  title: string;
  source: string;
  /** Prefer host for URLs; else episode/year for local files. */
  subtitle?: string;
  year?: string;
  episode?: string;
  isUrl: boolean;
  isMediaFile: boolean;
};

function stripUserinfo(url: URL): string {
  url.username = "";
  url.password = "";
  return url.toString();
}

function hostLabel(hostname: string): string {
  return hostname.replace(/^www\./i, "");
}

/**
 * Filename segment for display / aniparse. Never pass a full URL to aniparse —
 * it only understands release-style basenames (Show.S01E02.mkv).
 */
export function mediaBasename(input: string): string {
  const s = input.trim();
  if (!s) return s;
  // scheme://… (http, https, ftp, …)
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) {
    try {
      const u = new URL(s);
      const parts = decodeURIComponent(u.pathname.replace(/\/+$/, "")).split("/").filter(Boolean);
      const last = parts.pop() ?? "";
      return last || s;
    } catch {
      const tail = s.split("?")[0].split("#")[0].replace(/\\/g, "/");
      return tail.split("/").filter(Boolean).pop() || s;
    }
  }
  // Local paths and user:pass@host/dir/file.mkv (common Syncplay playlist form, no scheme)
  const norm = s.split("?")[0].split("#")[0].replace(/\\/g, "/");
  return lastPathSegment(norm) || s;
}

/**
 * Last non-empty segment, ignoring slashes inside square brackets.
 * Separator entries such as `-----[/nano]-----` are not paths,
 * and no real file or directory name can contain a slash.
 */
function lastPathSegment(path: string): string {
  let depth = 0;
  let last = "";
  let current = "";
  for (const ch of path) {
    if (ch === "[") depth++;
    else if (ch === "]" && depth > 0) depth--;
    if (ch === "/" && depth === 0) {
      if (current) last = current;
      current = "";
    } else {
      current += ch;
    }
  }
  return current || last;
}

/** Remote / authenticated path — not a local filesystem path. */
export function isNetworkMediaPath(input: string): boolean {
  const s = input.trim();
  if (!s) return false;
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) return true;
  if (s.includes("@")) return true;
  return false;
}

/**
 * Conservative display parsing.
 * - URLs: domain on subtitle (beats episode/year).
 * - Local media: full basename as title; episode + year on subtitle only.
 */
export function parseMediaInput(input: string): ParsedMedia {
  const source = input.trim();
  if (!source) {
    return { title: "", source: "", isUrl: false, isMediaFile: false };
  }

  if (/^https?:\/\//i.test(source)) {
    try {
      const url = new URL(source);
      const safe = stripUserinfo(new URL(source));
      const host = hostLabel(url.hostname);
      const path = decodeURIComponent(url.pathname.replace(/\/+$/, "") || "");
      const last = path.split("/").filter(Boolean).pop() ?? "";
      const platform = platformLabel(safe);

      if (platform) {
        return {
          title: platform === "YouTube" ? "YouTube video" : `${platform} video`,
          source: safe,
          subtitle: host,
          isUrl: true,
          isMediaFile: false,
        };
      }

      let title = last && last !== "watch" ? last : host;
      if (!last || last === "watch" || last === "v" || last === "embed") {
        title = host;
      }

      return {
        title,
        source: safe,
        subtitle: host,
        isUrl: true,
        isMediaFile: MEDIA_EXT.test(last),
      };
    } catch {
      return { title: source, source, isUrl: true, isMediaFile: false };
    }
  }

  const base = mediaBasename(source);
  const isMediaFile = MEDIA_EXT.test(base);
  const episode = extractEpisode(base);
  const year = extractYear(base);
  // Subtitle is episode only — years are not shown as secondary lines.
  const subtitle = formatFileMetaLine({ episode });

  if (isMediaFile) {
    return {
      title: base,
      source,
      subtitle,
      year,
      episode,
      isUrl: false,
      isMediaFile: true,
    };
  }

  return {
    title: base || source,
    source,
    subtitle,
    year,
    episode,
    isUrl: false,
    isMediaFile: false,
  };
}
