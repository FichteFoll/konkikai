import type { MediaItem, PlayerId, PlayerInfo } from "./types";

export const PLAYERS: PlayerInfo[] = [
  { id: "mpv", label: "mpv", detail: "Syncplay room" },
  { id: "spotify", label: "spotify", detail: "Music" },
  { id: "chromium", label: "chromium", detail: "Browser" },
  { id: "vlc", label: "vlc", detail: "Idle" },
];

export const PREFERRED_PLAYERS: PlayerId[] = ["mpv", "vlc", "spotify", "chromium"];

export const FILMS: MediaItem[] = [
  {
    id: "film-br2049",
    title: "Blade Runner 2049",
    artist: "Denis Villeneuve",
    year: "2017",
    duration: 163 * 60 + 45,
    source: "/media/movies/Blade Runner 2049 (2017).mkv",
    kind: "video",
  },
  {
    id: "film-arrival",
    title: "Arrival",
    artist: "Denis Villeneuve",
    year: "2016",
    duration: 116 * 60 + 12,
    source: "/media/movies/Arrival (2016).mkv",
    kind: "video",
  },
  {
    id: "film-her",
    title: "Her",
    artist: "Spike Jonze",
    year: "2013",
    duration: 126 * 60 + 8,
    source: "/media/movies/Her (2013).mkv",
    kind: "video",
  },
  {
    id: "film-drive",
    title: "Drive",
    artist: "Nicolas Winding Refn",
    year: "2011",
    duration: 100 * 60 + 21,
    source: "/media/movies/Drive (2011).mkv",
    kind: "video",
  },
  {
    id: "film-social",
    title: "The Social Network",
    artist: "David Fincher",
    year: "2010",
    duration: 120 * 60 + 3,
    source: "/media/movies/The Social Network (2010).mkv",
    kind: "video",
  },
  {
    id: "film-exmachina",
    title: "Ex Machina",
    artist: "Alex Garland",
    year: "2014",
    duration: 108 * 60 + 17,
    source: "/media/movies/Ex Machina (2014).mkv",
    kind: "video",
  },
  {
    id: "film-gits",
    title: "Ghost in the Shell",
    artist: "Mamoru Oshii",
    year: "1995",
    duration: 83 * 60 + 40,
    source: "/media/movies/Ghost in the Shell (1995).mkv",
    kind: "video",
  },
  {
    id: "film-heat",
    title: "Heat",
    artist: "Michael Mann",
    year: "1995",
    duration: 170 * 60 + 6,
    source: "/media/movies/Heat (1995).mkv",
    kind: "video",
  },
];

export const MUSIC: MediaItem[] = [
  {
    id: "track-nightcall",
    title: "Nightcall",
    artist: "Kavinsky",
    duration: 4 * 60 + 17,
    source: "spotify:track:nightcall",
    kind: "audio",
  },
  {
    id: "track-midnight",
    title: "Midnight City",
    artist: "M83",
    duration: 4 * 60 + 4,
    source: "spotify:track:midnight-city",
    kind: "audio",
  },
  {
    id: "track-intro",
    title: "Intro",
    artist: "The xx",
    duration: 2 * 60 + 7,
    source: "spotify:track:intro",
    kind: "audio",
  },
  {
    id: "track-teardrop",
    title: "Teardrop",
    artist: "Massive Attack",
    duration: 5 * 60 + 29,
    source: "spotify:track:teardrop",
    kind: "audio",
  },
  {
    id: "track-space",
    title: "Space Song",
    artist: "Beach House",
    duration: 5 * 60 + 20,
    source: "spotify:track:space-song",
    kind: "audio",
  },
  {
    id: "track-wait",
    title: "Wait",
    artist: "M83",
    duration: 5 * 60 + 43,
    source: "spotify:track:wait",
    kind: "audio",
  },
];

export const WEB: MediaItem[] = [
  {
    id: "web-lecture",
    title: "Designing for touch",
    artist: "YouTube",
    duration: 18 * 60 + 42,
    source: "https://youtube.com/watch?v=touch",
    kind: "video",
  },
  {
    id: "web-talk",
    title: "The future of remote playback",
    artist: "YouTube",
    duration: 26 * 60 + 11,
    source: "https://youtube.com/watch?v=remote",
    kind: "video",
  },
];

export function newItemId() {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return `item-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
