/** Player instance name from playerctl (e.g. "mpv", "spotify", "chromium.instance123"). */
export type PlayerId = string;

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
  /** Absolute or same-origin URL from the konkikai backend /thumb/... */
  thumbnail?: string;
}

export interface PlayerInfo {
  id: PlayerId;
  label: string;
  detail: string;
}
