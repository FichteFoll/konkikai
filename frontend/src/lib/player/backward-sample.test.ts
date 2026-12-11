import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { confirmsBackwardSample, type BackwardSample } from "./backward-sample.ts";

const sample = (position: number, receivedAt: number, playing = true): BackwardSample => ({
  position,
  receivedAt,
  playing,
});

describe("confirmsBackwardSample", () => {
  it("needs a previous sample", () => {
    assert.equal(confirmsBackwardSample(null, sample(10, 0)), false);
  });

  it("confirms a server that kept playing from the previous sample", () => {
    assert.equal(confirmsBackwardSample(sample(10, 0), sample(13, 3000)), true);
  });

  it("confirms samples of the same seek that arrive together", () => {
    assert.equal(confirmsBackwardSample(sample(10, 0), sample(10.02, 30)), true);
  });

  it("rejects a sample that does not follow the previous one", () => {
    assert.equal(confirmsBackwardSample(sample(10, 0), sample(40, 3000)), false);
    assert.equal(confirmsBackwardSample(sample(10, 0), sample(10, 3000)), false);
  });

  it("rejects samples queued during a freeze that arrive at once", () => {
    assert.equal(confirmsBackwardSample(sample(10, 0), sample(20, 50)), false);
  });

  it("confirms a paused server that stayed at the previous position", () => {
    assert.equal(confirmsBackwardSample(sample(0, 0, false), sample(0, 30_000, false)), true);
  });

  it("rejects a paused sample that moved away from the previous one", () => {
    assert.equal(confirmsBackwardSample(sample(0, 0, false), sample(5, 3000, false)), false);
  });

  it("rejects samples that disagree on whether the server plays", () => {
    assert.equal(confirmsBackwardSample(sample(10, 0), sample(10, 30, false)), false);
  });
});
