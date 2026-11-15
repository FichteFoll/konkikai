import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { courOf, faviconHref } from "./season.ts";

describe("courOf", () => {
  const cases: [string, Date, string][] = [
    ["January 1", new Date(2026, 0, 1), "winter"],
    ["March 31", new Date(2026, 2, 31), "winter"],
    ["April 1", new Date(2026, 3, 1), "spring"],
    ["June 30", new Date(2026, 5, 30), "spring"],
    ["July 1", new Date(2026, 6, 1), "summer"],
    ["September 30", new Date(2026, 8, 30), "summer"],
    ["October 1", new Date(2026, 9, 1), "fall"],
    ["December 31", new Date(2026, 11, 31), "fall"],
  ];
  for (const [label, date, cour] of cases) {
    it(`maps ${label} to ${cour}`, () => {
      assert.equal(courOf(date), cour);
    });
  }
});

describe("faviconHref", () => {
  it("points at the wheel of the current cour", () => {
    assert.equal(faviconHref(new Date(2026, 3, 1)), "/icons/konkikai-wheel-spring.svg");
  });
});
