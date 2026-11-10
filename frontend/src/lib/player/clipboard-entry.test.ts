import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { clipboardEntry } from "./clipboard-entry.ts";

describe("clipboardEntry", () => {
  it("trims the text", () => {
    assert.equal(clipboardEntry("  https://example.org/a.mkv \n"), "https://example.org/a.mkv");
  });

  it("takes the first non-empty line", () => {
    assert.equal(clipboardEntry("\n\n  first.mkv\nsecond.mkv"), "first.mkv");
  });

  it("handles CRLF line breaks", () => {
    assert.equal(clipboardEntry("a.mkv\r\nb.mkv"), "a.mkv");
  });

  it("returns null for empty or blank text", () => {
    assert.equal(clipboardEntry(""), null);
    assert.equal(clipboardEntry(" \n\t "), null);
  });
});
