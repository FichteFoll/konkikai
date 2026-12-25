const REGION_BY_CODES: Record<string, string> = {};
for (const [region, codes] of Object.entries({
  JP: "ja jpn",
  GB: "en eng",
  DE: "de ger deu",
  FR: "fr fre fra",
  ES: "es spa",
  IT: "it ita",
  PT: "pt por",
  RU: "ru rus",
  CN: "zh chi zho",
  KR: "ko kor",
  SA: "ar ara",
  PL: "pl pol",
  NL: "nl dut nld",
  SE: "sv swe",
  FI: "fi fin",
  NO: "no nor nob nno",
  DK: "da dan",
  TR: "tr tur",
  TH: "th tha",
  VN: "vi vie",
  ID: "id ind",
  MY: "ms may msa",
  CZ: "cs cze ces",
  HU: "hu hun",
  UA: "uk ukr",
  IL: "he heb",
  IN: "hi hin",
  GR: "el gre ell",
  RO: "ro rum ron",
})) {
  for (const code of codes.split(" ")) REGION_BY_CODES[code] = region;
}

/**
 * The flag emoji for a track language: the region subtag of `pt-BR` style codes,
 * else the country usually associated with an ISO 639 code. `null` when unknown.
 */
export function languageFlag(lang: string | null | undefined): string | null {
  const code = lang?.trim().toLowerCase();
  if (!code || code === "und") return null;
  const [base, subtag] = code.split(/[-_]/);
  const region =
    subtag?.length === 2 ? subtag : Object.hasOwn(REGION_BY_CODES, base) ? REGION_BY_CODES[base] : null;
  if (!region) return null;
  return String.fromCodePoint(...[...region.toUpperCase()].map((c) => 0x1f1a5 + c.charCodeAt(0)));
}
