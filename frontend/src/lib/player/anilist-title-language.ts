/** Which name a playlist row shows for a show matched on AniList. */
export type AnilistTitleLanguage = "parsed" | "english" | "romaji" | "native";

/** Titles of an AniList media by language, as far as the backend knows them. */
export type AnilistTitleNames = Partial<Record<Exclude<AnilistTitleLanguage, "parsed">, string>>;

export const ANILIST_TITLE_LANGUAGE_OPTIONS: readonly {
  value: AnilistTitleLanguage;
  label: string;
}[] = [
  { value: "parsed", label: "Parsed" },
  { value: "english", label: "English" },
  { value: "romaji", label: "Romaji" },
  { value: "native", label: "Native" },
];

export function parseAnilistTitleLanguage(value: unknown): AnilistTitleLanguage {
  const known = ANILIST_TITLE_LANGUAGE_OPTIONS.find((option) => option.value === value);
  return known ? known.value : "parsed";
}

/** The AniList name in `language`, or the parsed title when there is none. */
export function displayTitle(
  parsedTitle: string,
  names: AnilistTitleNames | undefined,
  language: AnilistTitleLanguage,
): string {
  if (language === "parsed") return parsedTitle;
  return names?.[language] || parsedTitle;
}
