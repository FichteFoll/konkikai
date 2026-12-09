export type AnilistRef =
  | { kind: "empty" }
  | { kind: "id"; id: number }
  | { kind: "search"; query: string };

const BARE_ID = /^\d{1,9}$/;
const ANIME_URL = /^(?:https?:\/\/)?(?:www\.)?anilist\.co\/anime\/(\d+)(?:[/?#].*)?$/i;

const FORMAT_LABELS: Record<string, string> = {
  TV: "TV",
  TV_SHORT: "TV Short",
  MOVIE: "Movie",
  SPECIAL: "Special",
  OVA: "OVA",
  ONA: "ONA",
  MUSIC: "Music",
};

/** Read the mapping dialog's input as an AniList id (bare or anime URL) or a search text. */
export function parseAnilistRef(input: string): AnilistRef {
  const text = input.trim();
  if (!text) return { kind: "empty" };
  if (BARE_ID.test(text) && Number(text) > 0) return { kind: "id", id: Number(text) };
  const url = ANIME_URL.exec(text);
  if (url) return { kind: "id", id: Number(url[1]) };
  return { kind: "search", query: text.replace(/\s+/g, " ") };
}

/** Human-readable label for AniList's `Media.format` enum. */
export function anilistFormatLabel(format: string | null | undefined): string {
  if (format == null) return "";
  return FORMAT_LABELS[format] ?? format;
}
