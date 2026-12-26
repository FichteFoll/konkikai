import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { rowTextLayout, rowTitleState } from "./playlist-row-style.ts";

describe("rowTitleState", () => {
  it("is null without any flag", () => {
    assert.equal(rowTitleState({ missing: false, network: false, played: false }), null);
  });

  it("reports each flag on its own", () => {
    assert.equal(rowTitleState({ missing: true, network: false, played: false }), "missing");
    assert.equal(rowTitleState({ missing: false, network: true, played: false }), "network");
    assert.equal(rowTitleState({ missing: false, network: false, played: true }), "played");
  });

  it("prefers missing over network and played", () => {
    assert.equal(rowTitleState({ missing: true, network: true, played: true }), "missing");
    assert.equal(rowTitleState({ missing: true, network: false, played: true }), "missing");
    assert.equal(rowTitleState({ missing: true, network: true, played: false }), "missing");
  });

  it("prefers network over played", () => {
    assert.equal(rowTitleState({ missing: false, network: true, played: true }), "network");
  });
});

describe("rowTextLayout", () => {
  const row = { available: 200, title: 100, episode: 30, badges: 0, gap: 6 };

  it("keeps everything on one line when it fits exactly", () => {
    assert.equal(rowTextLayout({ ...row, badges: 58 }), "inline");
    assert.equal(rowTextLayout({ ...row, title: 164 }), "inline");
  });

  it("moves only the badges when title and episode fit without them", () => {
    assert.equal(rowTextLayout({ ...row, badges: 59 }), "badges-below");
  });

  it("wraps a title that does not fit next to its episode, with or without badges", () => {
    assert.equal(rowTextLayout({ ...row, title: 165 }), "wrapped");
    assert.equal(rowTextLayout({ ...row, title: 165, badges: 40 }), "wrapped");
  });

  it("leaves no gap for a missing episode", () => {
    assert.equal(rowTextLayout({ ...row, title: 200, episode: 0 }), "inline");
  });
});
