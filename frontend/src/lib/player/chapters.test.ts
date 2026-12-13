import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  chapterIndexAt,
  chapterLabel,
  chapterStepTarget,
  currentChapterIndex,
  parseChapters,
} from "./chapters.ts";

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

describe("chapterStepTarget", () => {
  it("returns null without chapters", () => {
    assert.equal(chapterStepTarget([], null, 100, 1), null);
    assert.equal(chapterStepTarget([], 0, 100, -1), null);
  });

  it("returns the neighbors of the middle chapter", () => {
    assert.equal(chapterStepTarget(chapters, 1, 500, -1), chapters[0]);
    assert.equal(chapterStepTarget(chapters, 1, 500, 1), chapters[2]);
  });

  it("returns null before the first and after the last chapter", () => {
    assert.equal(chapterStepTarget(chapters, 0, 10, -1), null);
    assert.equal(chapterStepTarget(chapters, 2, 2000, 1), null);
  });

  it("uses the chapter containing the position when none is reported", () => {
    assert.equal(chapterStepTarget(chapters, null, 100, 1), chapters[2]);
    assert.equal(chapterStepTarget(chapters, null, 100, -1), chapters[0]);
  });
});

describe("chapterLabel", () => {
  it("uses the title as is", () => {
    assert.equal(chapterLabel({ index: 1, time: 90, title: " Opening " }), " Opening ");
  });

  it("numbers chapters with a blank or missing title from one", () => {
    assert.equal(chapterLabel({ index: 1, time: 90, title: "  " }), "Chapter 2");
    assert.equal(chapterLabel({ index: 0, time: 0, title: null }), "Chapter 1");
    assert.equal(chapterLabel({ index: 2, time: 5 }), "Chapter 3");
  });
});
