import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { chapterIndexAt, currentChapterIndex, parseChapters } from "./chapters.ts";

const chapters = [
  { index: 0, time: 0 },
  { index: 1, time: 90 },
  { index: 2, time: 1300 },
];

describe("chapterIndexAt", () => {
  it("picks the last chapter that started", () => {
    assert.equal(chapterIndexAt(0, chapters), 0);
    assert.equal(chapterIndexAt(89.96, chapters), 1);
    assert.equal(chapterIndexAt(500, chapters), 1);
    assert.equal(chapterIndexAt(5000, chapters), 2);
  });
});

describe("parseChapters", () => {
  it("drops chapters without a usable time and numbers the rest", () => {
    assert.deepEqual(
      parseChapters([
        { time: -1 },
        { time: Number.NaN },
        { time: 3, title: "A" },
        { index: 7, time: 9 },
      ]),
      [
        { index: 0, time: 3, title: "A" },
        { index: 7, time: 9, title: null },
      ],
    );
  });
});

describe("currentChapterIndex", () => {
  it("prefers the reported chapter", () => {
    assert.equal(currentChapterIndex(2, chapters, 0), 2);
  });

  it("falls back to the position, or null without chapters", () => {
    assert.equal(currentChapterIndex(-1, chapters, 100), 1);
    assert.equal(currentChapterIndex(null, [], 100), null);
  });
});
