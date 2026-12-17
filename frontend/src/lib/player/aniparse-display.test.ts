import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { displayFromBackend } from "./aniparse-display.ts";

describe("displayFromBackend", () => {
  it("shows the title, episode and year as the backend read them", () => {
    const d = displayFromBackend({
      title: "Pocket Monsters (2023)",
      episode: 99,
      episodeTitle: null,
      year: 2023,
    });
    assert.deepEqual(d, {
      title: "Pocket Monsters (2023)",
      episodeLabel: "EP99",
      subParts: [],
      year: "2023",
    });
  });

  it("puts the episode title on the second line", () => {
    const d = displayFromBackend({ title: "Some Show", episode: 3, episodeTitle: "Arrival", year: null });
    assert.deepEqual(d?.subParts, ["Arrival"]);
  });

  it("shows a question mark for an episode without a series title", () => {
    const d = displayFromBackend({ title: null, episode: 34, episodeTitle: "Telepathy", year: null });
    assert.equal(d?.title, "?");
    assert.equal(d?.episodeLabel, "EP34");
    assert.deepEqual(d?.subParts, ["Telepathy"]);
  });

  it("keeps no title for an episode title alone", () => {
    const d = displayFromBackend({ title: null, episode: null, episodeTitle: "X", year: null });
    assert.equal(d?.title, null);
    assert.equal(d?.episodeLabel, undefined);
    assert.deepEqual(d?.subParts, ["X"]);
  });

  it("gives nothing without a display", () => {
    assert.equal(displayFromBackend(null), null);
    assert.equal(displayFromBackend(undefined), null);
  });
});
