const MEDIA_EXT =
  /\.(mkv|mp4|webm|avi|mov|m4v|wmv|flv|ts|m2ts|mpg|mpeg|mp3|flac|m4a|aac|ogg|opus|wav)(\?.*)?$/i;

/**
 * Build an AniList/IMDb lookup string from a raw filename (no aniparse).
 * Strips extension and common release tags so resolve is less noisy.
 */
export function lookupQueryFromFilename(name: string): string {
  let s = (name || "").trim();
  if (!s) return "";
  s = s.replace(MEDIA_EXT, "");
  // [Group], (2024), {tags}
  s = s.replace(/\[.*?\]/g, " ");
  s = s.replace(/\{.*?\}/g, " ");
  s = s.replace(/\(\d{4}\)/g, " ");
  // resolution / codec tokens
  s = s.replace(
    /\b(1080p|720p|2160p|480p|4k|hevc|x264|x265|web-?dl|bluray|bdrip|aac|flac|opus|10bit|8bit)\b/gi,
    " ",
  );
  // Single dots separate words ("Show.Name.E05"), but an ellipsis is part of
  // the title, and a search script may only match it verbatim.
  s = s.replace(/_+|(?<!\.)\.(?!\.)/g, " ");
  s = s.replace(/\s+/g, " ").trim();
  // trailing season S01 is noise for AniList; S2+ kept
  s = s.replace(/\s+S0*1\s*$/i, "").trim();
  return s;
}
