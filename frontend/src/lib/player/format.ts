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

/** The `EP08`-style label of an episode number the backend read from a file name. */
export function formatEpisodeLabel(n: number): string {
  // Always EP08-style (zero-padded), independent of source formatting.
  return `EP${String(n).padStart(2, "0")}`;
}

export type ParsedMedia = {
  title: string;
  source: string;
  /** Host of a URL. */
  subtitle?: string;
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
 * Build the title and subtitle of a playlist entry
 * before the backend has read its name.
 * - Video platform URLs: a placeholder title, the host as subtitle.
 * - Other URLs: the last path segment (or the host) as title, the host as subtitle.
 * - Local media: the base name as title.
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

  if (isMediaFile) {
    return {
      title: base,
      source,
      isUrl: false,
      isMediaFile: true,
    };
  }

  return {
    title: base || source,
    source,
    isUrl: false,
    isMediaFile: false,
  };
}
