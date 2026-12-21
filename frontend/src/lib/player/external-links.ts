/** AniList page of an anime, by its media id. */
export function anilistMediaUrl(id: number): string {
  return `https://anilist.co/anime/${id}/`;
}

/** Backend redirect that resolves the title on IMDb only when the link is followed. */
export function imdbRedirectPath(query: string): string {
  return `/api/imdb_redirect?title=${encodeURIComponent(query)}`;
}

/** AniDB is captcha-gated; open the title search page in the browser. */
export function anidbSearchUrl(query: string): string {
  return `https://anidb.net/perl-bin/animedb.pl?show=animelist&adb.search=${encodeURIComponent(query)}`;
}

export function myAnimeListSearchUrl(query: string): string {
  return `https://myanimelist.net/anime.php?cat=anime&q=${encodeURIComponent(query)}`;
}

/** Staff-list search with the title pre-filled (captcha-gated, fine in the browser). */
export function keyframeStaffSearchUrl(query: string): string {
  const q = encodeURIComponent(query);
  return `https://keyframe-staff-list.com/staff-lists?q=${q}&sort=lastModified_-1`;
}

/** `href` resolved against `base`; absolute hrefs are kept as they are. */
export function absoluteUrl(href: string, base: string): string {
  return new URL(href, base).href;
}
