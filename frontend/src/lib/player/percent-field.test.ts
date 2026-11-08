import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { parsePercentField } from "./percent-field.ts";

const invalid = { ok: false, error: "Enter a whole number from 1 to 100" };

describe("parsePercentField", () => {
  it("accepts an empty field as the server default", () => {
    assert.deepEqual(parsePercentField(""), { ok: true, value: "" });
  });

  it("accepts the bounds", () => {
    assert.deepEqual(parsePercentField("1"), { ok: true, value: "1" });
    assert.deepEqual(parsePercentField("100"), { ok: true, value: "100" });
  });

  it("trims surrounding whitespace", () => {
    assert.deepEqual(parsePercentField(" 50 "), { ok: true, value: "50" });
  });

  it("rejects values outside 1-100", () => {
    assert.deepEqual(parsePercentField("0"), invalid);
    assert.deepEqual(parsePercentField("101"), invalid);
  });

  it("rejects fractions and text", () => {
    assert.deepEqual(parsePercentField("2.5"), invalid);
    assert.deepEqual(parsePercentField("abc"), invalid);
  });
});
