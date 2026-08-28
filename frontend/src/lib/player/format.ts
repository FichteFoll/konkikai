/** Shared formatting helpers for the player UI. */

export function clamp(n: number, min: number, max: number) {
  return Math.min(max, Math.max(min, n));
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
 * Add entries here when supporting more platforms — keep in sync with
 * resolve_title.py ALLOWED_HOST_SUFFIXES on the backend.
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

/** http(s) URL on an allowlisted host — safe to call /api/resolve_title. */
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

export type ParsedMedia = {
  title: string;
  source: string;
  subtitle?: string;
  year?: string;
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
 * Conservative display parsing.
 * URLs: strip user:pass, domain as subtitle; never title a YT link "watch".
 * Local media files: full basename, no bracket stripping.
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

  const base = source.split(/[/\\]/).pop() || source;
  const isMediaFile = MEDIA_EXT.test(base);

  if (isMediaFile) {
    const yearMatch = base.match(/(?:^|[^\d])((?:19|20)\d{2})(?:[^\d]|$)/);
    return {
      title: base,
      source,
      year: yearMatch?.[1],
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
