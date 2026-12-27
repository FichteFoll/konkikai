export type PlaybackStatus = "Playing" | "Paused" | "Stopped";
export type ThemePreference = "system" | "light" | "dark";
export type SkipSeconds = 5 | 10 | 30;
export type MediaKind = "video" | "audio";

export interface MediaItem {
  id: string;
  title: string;
  artist: string;
  duration: number;
  source: string;
  kind: MediaKind;
  year?: string;
  /** EP08 — keep visible beside a truncated series title */
  episodeLabel?: string;
  /** Second line: domain for URLs, etc. */
  subtitle?: string;
  /** The file name a direct link is read by, which its server may have sent. */
  fileName?: string;
  /** Whether the source is a link to a video site. */
  videoLink?: boolean;
  /** False while the title of a video link is a placeholder. */
  titleResolved?: boolean;
  /** Channel name of a video link, when known. */
  channel?: string;
  /** Absolute or same-origin URL from the konkikai backend /thumb/... */
  thumbnail?: string;
}
