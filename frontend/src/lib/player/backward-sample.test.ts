import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  confirmsBackwardSample,
  type BackwardSample,
} from "./backward-sample.ts";

const sample = (
  position: number,
  receivedAt: number,
  playerId = "mpv",
): BackwardSample => ({
  playerId,
  position,
  receivedAt,
});

describe("confirmsBackwardSample", () => {
  it("needs a previous sample", () => {
    assert.equal(confirmsBackwardSample(null, sample(10, 0)), false);
  });

  it("confirms a server that kept playing from the previous sample", () => {
    assert.equal(confirmsBackwardSample(sample(10, 0), sample(13, 3000)), true);
  });

  it("confirms samples of the same seek that arrive together", () => {
    assert.equal(
      confirmsBackwardSample(sample(10, 0), sample(10.02, 30)),
      true,
    );
  });

  it("rejects a sample that does not follow the previous one", () => {
    assert.equal(
      confirmsBackwardSample(sample(10, 0), sample(40, 3000)),
      false,
    );
    assert.equal(
      confirmsBackwardSample(sample(10, 0), sample(10, 3000)),
      false,
    );
  });

  it("rejects samples queued during a freeze that arrive at once", () => {
    assert.equal(confirmsBackwardSample(sample(10, 0), sample(20, 50)), false);
  });

  it("rejects a sample of another player", () => {
    assert.equal(
      confirmsBackwardSample(sample(10, 0), sample(13, 3000, "vlc")),
      false,
    );
  });
});
