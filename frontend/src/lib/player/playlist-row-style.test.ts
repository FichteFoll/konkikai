import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { rowTitleState } from "./playlist-row-style.ts";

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
