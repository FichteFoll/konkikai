import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { verticalSwipe } from "./vertical-swipe.ts";

describe("verticalSwipe", () => {
  it("ignores a tap", () => {
    assert.equal(verticalSwipe(0, 0, 80), null);
    assert.equal(verticalSwipe(3, -5, 0), null);
  });

  it("ignores a mostly horizontal drag", () => {
    assert.equal(verticalSwipe(120, -60, 200), null);
    assert.equal(verticalSwipe(-50, 50, 200), null);
  });

  it("ignores a short slow drag", () => {
    assert.equal(verticalSwipe(0, -30, 400), null);
  });

  it("recognizes a long drag up and down, however slow", () => {
    assert.equal(verticalSwipe(10, -80, 2000), "up");
    assert.equal(verticalSwipe(-10, 80, 2000), "down");
  });

  it("recognizes a short fast flick", () => {
    assert.equal(verticalSwipe(2, -20, 30), "up");
    assert.equal(verticalSwipe(0, 20, 0), "down");
  });
});
