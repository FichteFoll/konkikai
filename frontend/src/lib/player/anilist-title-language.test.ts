import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { displayTitle, parseAnilistTitleLanguage } from "./anilist-title-language.ts";

const names = { romaji: "Sousou no Frieren", english: "Frieren: Beyond Journey's End" };

describe("displayTitle", () => {
  it("keeps the parsed title by default", () => {
    assert.equal(displayTitle("Frieren", names, "parsed"), "Frieren");
  });

  it("shows the AniList name of the chosen language", () => {
    assert.equal(displayTitle("Frieren", names, "english"), "Frieren: Beyond Journey's End");
    assert.equal(displayTitle("Frieren", names, "romaji"), "Sousou no Frieren");
  });

  it("falls back to the parsed title without a name in that language", () => {
    assert.equal(displayTitle("Frieren", names, "native"), "Frieren");
    assert.equal(displayTitle("Frieren", undefined, "english"), "Frieren");
  });
});

describe("parseAnilistTitleLanguage", () => {
  it("falls back to the parsed title for unknown values", () => {
    assert.equal(parseAnilistTitleLanguage("native"), "native");
    assert.equal(parseAnilistTitleLanguage("kanji"), "parsed");
    assert.equal(parseAnilistTitleLanguage(undefined), "parsed");
  });
});
