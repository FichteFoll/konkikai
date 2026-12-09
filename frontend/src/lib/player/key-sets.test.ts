import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { keepIfEqual } from "./key-sets.ts";

describe("keepIfEqual", () => {
  it("returns prev when both sets hold the same keys", () => {
    const prev = new Set(["a", "b"]);
    assert.equal(keepIfEqual(prev, new Set(["b", "a"])), prev);
  });

  it("returns next when the keys differ", () => {
    const prev = new Set(["a", "b"]);
    const next = new Set(["a", "c"]);
    assert.equal(keepIfEqual(prev, next), next);
    const bigger = new Set(["a", "b", "c"]);
    assert.equal(keepIfEqual(prev, bigger), bigger);
  });

  it("returns prev for two empty sets", () => {
    const prev = new Set<string>();
    assert.equal(keepIfEqual(prev, new Set()), prev);
  });
});
