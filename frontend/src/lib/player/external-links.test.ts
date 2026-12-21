import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  absoluteUrl,
  anidbSearchUrl,
  anilistMediaUrl,
  imdbRedirectPath,
  keyframeStaffSearchUrl,
  myAnimeListSearchUrl,
} from "./external-links.ts";

const query = "Frieren & Fern Sōsō";
const encoded = "Frieren%20%26%20Fern%20S%C5%8Ds%C5%8D";

describe("external link builders", () => {
  it("links an AniList anime by its id", () => {
    assert.equal(anilistMediaUrl(154587), "https://anilist.co/anime/154587/");
  });

  it("points IMDb at the backend redirect", () => {
    assert.equal(imdbRedirectPath(query), `/api/imdb_redirect?title=${encoded}`);
  });

  it("searches AniDB for the title", () => {
    assert.equal(
      anidbSearchUrl(query),
      `https://anidb.net/perl-bin/animedb.pl?show=animelist&adb.search=${encoded}`,
    );
  });

  it("searches MyAnimeList for the title", () => {
    assert.equal(
      myAnimeListSearchUrl(query),
      `https://myanimelist.net/anime.php?cat=anime&q=${encoded}`,
    );
  });

  it("searches the KeyFrame staff lists for the title", () => {
    assert.equal(
      keyframeStaffSearchUrl(query),
      `https://keyframe-staff-list.com/staff-lists?q=${encoded}&sort=lastModified_-1`,
    );
  });
});

describe("absoluteUrl", () => {
  it("resolves a path against the page's origin", () => {
    assert.equal(
      absoluteUrl("/api/imdb_redirect?title=a", "http://127.0.0.1:5000/"),
      "http://127.0.0.1:5000/api/imdb_redirect?title=a",
    );
  });

  it("keeps an absolute URL", () => {
    assert.equal(
      absoluteUrl("https://anilist.co/anime/154587/", "http://127.0.0.1:5000/playlist"),
      "https://anilist.co/anime/154587/",
    );
  });
});
