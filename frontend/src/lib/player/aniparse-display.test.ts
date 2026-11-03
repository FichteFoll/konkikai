import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { displayFromAniparse } from "./aniparse-display.ts";

function display(series: Record<string, unknown>) {
  return displayFromAniparse(
    { available: true, parsed: { series: [series] }, confidence: 1 },
    "file.mkv",
  );
}

describe("displayFromAniparse", () => {
  it("keeps the year of the series title", () => {
    const d = display({
      title: "Pocket Monsters",
      year: [{ number: 2023 }],
      episode: [{ number: 99 }],
    });
    assert.equal(d?.title, "Pocket Monsters (2023)");
    assert.equal(d?.episodeLabel, "EP99");
  });

  it("puts the season after the year", () => {
    const d = display({ title: "Some Show", year: [{ number: 2026 }], season: [{ number: 2 }] });
    assert.equal(d?.title, "Some Show (2026) S2");
  });

  it("leaves a title without a year unchanged", () => {
    assert.equal(display({ title: "Some Show" })?.title, "Some Show");
  });
});
