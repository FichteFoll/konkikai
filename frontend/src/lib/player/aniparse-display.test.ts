import { describe, it } from "node:test";
import assert from "node:assert/strict";
import type { ParseDisplay } from "./api.ts";
import { displayFromBackend } from "./aniparse-display.ts";

describe("displayFromBackend", () => {
  it("shows the title, episode and year as the backend read them", () => {
    const d = displayFromBackend({
      title: "Pocket Monsters (2023)",
      episode: 99,
      episodeTitle: null,
      year: 2023,
      kind: null,
    });
    assert.deepEqual(d, {
      title: "Pocket Monsters (2023)",
      episodeLabel: "EP99",
      subParts: [],
      year: "2023",
    });
  });

  it("puts the episode title on the second line", () => {
    const d = displayFromBackend({ title: "Some Show", episode: 3, episodeTitle: "Arrival", year: null, kind: null });
    assert.deepEqual(d?.subParts, ["Arrival"]);
  });

  it("shows a question mark for an episode without a series title", () => {
    const d = displayFromBackend({ title: null, episode: 34, episodeTitle: "Telepathy", year: null, kind: null });
    assert.equal(d?.title, "?");
    assert.equal(d?.episodeLabel, "EP34");
    assert.deepEqual(d?.subParts, ["Telepathy"]);
  });

  it("keeps no title for an episode title alone", () => {
    const d = displayFromBackend({ title: null, episode: null, episodeTitle: "X", year: null, kind: null });
    assert.equal(d?.title, null);
    assert.equal(d?.episodeLabel, undefined);
    assert.deepEqual(d?.subParts, ["X"]);
  });

  it("shows the kind of a special episode on the second line without an episode label", () => {
    const d = displayFromBackend({ title: "Show", episode: null, episodeTitle: null, year: null, kind: "NCED 2" });
    assert.equal(d?.title, "Show");
    assert.equal(d?.episodeLabel, undefined);
    assert.deepEqual(d?.subParts, ["NCED 2"]);
  });

  it("puts the kind before the episode title and keeps the episode label", () => {
    const d = displayFromBackend({ title: "Show", episode: 2, episodeTitle: "Arrival", year: null, kind: "OVA" });
    assert.equal(d?.episodeLabel, "EP02");
    assert.deepEqual(d?.subParts, ["OVA", "Arrival"]);
  });

  it("shows a question mark for a kind without a series title", () => {
    const d = displayFromBackend({ title: null, episode: null, episodeTitle: null, year: null, kind: "NCOP" });
    assert.equal(d?.title, "?");
  });

  it("shows the tag of a regular episode on the second line", () => {
    const d = displayFromBackend({ title: "Show", episode: 3, episodeTitle: null, year: null, kind: "NCOP" });
    assert.equal(d?.episodeLabel, "EP03");
    assert.deepEqual(d?.subParts, ["NCOP"]);
  });

  it("tolerates a display with missing fields", () => {
    const d = displayFromBackend({ title: "Show" } as ParseDisplay);
    assert.deepEqual(
      { title: d?.title, episodeLabel: d?.episodeLabel, subParts: d?.subParts, year: d?.year },
      { title: "Show", episodeLabel: undefined, subParts: [], year: undefined },
    );
  });

  it("gives nothing without a display", () => {
    assert.equal(displayFromBackend(null), null);
    assert.equal(displayFromBackend(undefined), null);
  });
});
