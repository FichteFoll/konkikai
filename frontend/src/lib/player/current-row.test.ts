import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { currentRowDirection } from "./current-row.ts";

const area = { top: 100, bottom: 500 };

describe("currentRowDirection", () => {
  it("points up for a row fully above the area", () => {
    assert.equal(currentRowDirection({ top: 20, bottom: 60 }, area), "up");
  });

  it("points down for a row fully below the area", () => {
    assert.equal(currentRowDirection({ top: 600, bottom: 640 }, area), "down");
  });

  it("is null for a row fully inside the area", () => {
    assert.equal(currentRowDirection({ top: 200, bottom: 240 }, area), null);
  });

  it("is null for a row overlapping the top edge", () => {
    assert.equal(currentRowDirection({ top: 80, bottom: 120 }, area), null);
  });

  it("is null for a row overlapping the bottom edge", () => {
    assert.equal(currentRowDirection({ top: 480, bottom: 520 }, area), null);
  });

  it("counts a row that only touches an edge as outside", () => {
    assert.equal(currentRowDirection({ top: 60, bottom: 100 }, area), "up");
    assert.equal(currentRowDirection({ top: 500, bottom: 540 }, area), "down");
  });
});
