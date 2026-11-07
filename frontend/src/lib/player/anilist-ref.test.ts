import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { anilistFormatLabel, parseAnilistRef } from "./anilist-ref.ts";

describe("parseAnilistRef", () => {
  it("treats blank input as empty", () => {
    assert.deepEqual(parseAnilistRef(""), { kind: "empty" });
    assert.deepEqual(parseAnilistRef("  \t "), { kind: "empty" });
  });

  it("reads a bare positive number as an id", () => {
    assert.deepEqual(parseAnilistRef(" 166531 "), { kind: "id", id: 166531 });
  });

  it("searches for zero and for numbers longer than nine digits", () => {
    assert.deepEqual(parseAnilistRef("0"), { kind: "search", query: "0" });
    assert.deepEqual(parseAnilistRef("1234567890"), { kind: "search", query: "1234567890" });
  });

  it("reads the id from an AniList anime URL", () => {
    const id = { kind: "id", id: 166531 };
    assert.deepEqual(parseAnilistRef("https://anilist.co/anime/166531/Oshi-no-Ko-2nd-Season/"), id);
    assert.deepEqual(parseAnilistRef("https://anilist.co/anime/166531"), id);
    assert.deepEqual(parseAnilistRef("http://www.anilist.co/anime/166531?x=1"), id);
    assert.deepEqual(parseAnilistRef("anilist.co/anime/166531#top"), id);
    assert.deepEqual(parseAnilistRef("HTTPS://AniList.co/Anime/166531/"), id);
  });

  it("searches for a manga URL instead of reading an id", () => {
    assert.deepEqual(parseAnilistRef("https://anilist.co/manga/30002"), {
      kind: "search",
      query: "https://anilist.co/manga/30002",
    });
  });

  it("searches for other text with whitespace collapsed", () => {
    assert.deepEqual(parseAnilistRef("  Oshi   no\tKo S2 "), {
      kind: "search",
      query: "Oshi no Ko S2",
    });
  });
});

describe("anilistFormatLabel", () => {
  it("labels every AniList format", () => {
    assert.equal(anilistFormatLabel("TV"), "TV");
    assert.equal(anilistFormatLabel("TV_SHORT"), "TV Short");
    assert.equal(anilistFormatLabel("MOVIE"), "Movie");
    assert.equal(anilistFormatLabel("SPECIAL"), "Special");
    assert.equal(anilistFormatLabel("OVA"), "OVA");
    assert.equal(anilistFormatLabel("ONA"), "ONA");
    assert.equal(anilistFormatLabel("MUSIC"), "Music");
  });

  it("gives an empty label without a format", () => {
    assert.equal(anilistFormatLabel(null), "");
  });

  it("passes unknown formats through", () => {
    assert.equal(anilistFormatLabel("NOVEL"), "NOVEL");
  });
});
