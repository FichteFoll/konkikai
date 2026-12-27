import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { filterChoices, usesPicker, type TrackChoice } from "./track-choices.ts";

const choices = (count: number): TrackChoice[] =>
  Array.from({ length: count }, (_, index) => ({ id: index + 1, label: `Track ${index + 1}` }));

describe("usesPicker", () => {
  it("keeps up to 6 choices as buttons and uses the picker from 7 on", () => {
    assert.deepEqual([0, 6, 7].map((count) => usesPicker(choices(count))), [false, false, true]);
  });
});

describe("filterChoices", () => {
  const CHOICES: TrackChoice[] = [
    { id: 1, label: "German", lang: "de" },
    { id: 2, label: "Signs and Songs", lang: "eng" },
    { id: 3, label: "Songs", lang: null },
    { id: 4, label: "1080p60", detail: "399 - 1920x1080 (1080p60) (av1 60 fps 1713 kbps)" },
  ];
  const ids = (query: string) => filterChoices(CHOICES, query).map((choice) => choice.id);

  it("matches the label and keeps the order", () => {
    assert.deepEqual(ids("songs"), [2, 3]);
  });

  it("matches the language code", () => {
    assert.deepEqual(ids("de"), [1]);
  });

  it("matches the detail", () => {
    assert.deepEqual(ids("1920x1080"), [4]);
  });

  it("requires every word, in any order and across the fields", () => {
    assert.deepEqual(ids("songs  eng signs"), [2]);
  });

  it("ignores case in the query and in the choice", () => {
    assert.deepEqual(ids("gERMAN"), [1]);
  });

  it("returns every choice for a blank query", () => {
    assert.deepEqual(ids(""), [1, 2, 3, 4]);
    assert.deepEqual(ids("  "), [1, 2, 3, 4]);
  });

  it("returns nothing without a match", () => {
    assert.deepEqual(ids("french"), []);
  });
});
