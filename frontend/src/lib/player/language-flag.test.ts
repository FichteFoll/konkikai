import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { languageFlag } from "./language-flag.ts";

describe("languageFlag", () => {
  it("maps ISO 639-1 and 639-2 codes to a flag", () => {
    assert.equal(languageFlag("jpn"), "\u{1F1EF}\u{1F1F5}");
    assert.equal(languageFlag("ja"), "\u{1F1EF}\u{1F1F5}");
    assert.equal(languageFlag("eng"), "\u{1F1EC}\u{1F1E7}");
    assert.equal(languageFlag("ger"), "\u{1F1E9}\u{1F1EA}");
    assert.equal(languageFlag("deu"), "\u{1F1E9}\u{1F1EA}");
  });

  it("prefers a region subtag over the language", () => {
    assert.equal(languageFlag("pt-BR"), "\u{1F1E7}\u{1F1F7}");
    assert.equal(languageFlag("en_US"), "\u{1F1FA}\u{1F1F8}");
  });

  it("gives null for unknown, undetermined or empty input", () => {
    assert.equal(languageFlag("und"), null);
    assert.equal(languageFlag("xyz"), null);
    assert.equal(languageFlag(""), null);
    assert.equal(languageFlag(null), null);
    assert.equal(languageFlag(undefined), null);
  });
});
