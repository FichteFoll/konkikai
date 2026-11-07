import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { type DropRow, resolveDropRank, sectionAppendRank } from "./playlist-drop.ts";

/**
 * Rest rows from space-separated tokens: `v` visible, `h` hidden by the
 * filter, `c` hidden by a collapsed group; a trailing `!` forbids dropping
 * in front of the row.
 */
function rows(spec: string): DropRow[] {
  return spec.split(" ").map((token) => ({
    visible: token[0] === "v",
    collapsed: token[0] === "c",
    canDropBefore: !token.endsWith("!"),
  }));
}

const SIDE = "-".repeat(10);
const start = (name: string) => `${SIDE}[${name}]${SIDE}`;
const end = (name: string) => `${SIDE}[/${name}]${SIDE}`;

describe("resolveDropRank", () => {
  it("drops in front of the row below when all rows are visible", () => {
    const all = rows("v v v v");
    for (let below = 0; below <= all.length; below++) {
      for (let origin = 0; origin <= all.length; origin++) {
        assert.equal(
          resolveDropRank(all, below, origin),
          below,
          `below ${below}, origin ${origin}`,
        );
      }
    }
  });

  describe("with filter-hidden rows between A and B", () => {
    // A at 0, two hidden rows, B at 3, C at 4
    const filtered = rows("v h h v v");

    it("lands right after A when dragged down", () => {
      assert.equal(resolveDropRank(filtered, 3, 0), 1);
    });

    it("lands right before B when dragged up", () => {
      assert.equal(resolveDropRank(filtered, 3, 4), 3);
      assert.equal(resolveDropRank(filtered, 3, 5), 3);
    });

    it("stays at the origin when dropped back into its own gap", () => {
      assert.equal(resolveDropRank(filtered, 3, 1), 1);
      assert.equal(resolveDropRank(filtered, 3, 2), 2);
      assert.equal(resolveDropRank(filtered, 3, 3), 3);
    });

    it("treats hidden rows at the top of the list as a gap below no row", () => {
      const top = rows("h h v");
      assert.equal(resolveDropRank(top, 2, 3), 2);
      assert.equal(resolveDropRank(top, 2, 1), 1);
    });

    it("treats hidden rows at the end of the list as a gap above the end", () => {
      const tail = rows("v h h");
      assert.equal(resolveDropRank(tail, 3, 0), 1);
      assert.equal(resolveDropRank(tail, 3, 3), 3);
    });
  });

  describe("below a collapsed group with an end marker", () => {
    // X, header, two collapsed members, collapsed end marker, Y
    const collapsed = rows("v v c c c v");

    it("lands after the end marker when dragged down", () => {
      assert.equal(resolveDropRank(collapsed, 5, 0), 5);
    });

    it("lands after the end marker when dragged up", () => {
      assert.equal(resolveDropRank(collapsed, 5, 6), 5);
    });

    it("lands right after the end marker when filter-hidden rows follow", () => {
      // as above, with a filter-hidden row between the end marker and Y
      const filtered = rows("v v c c c h v");
      assert.equal(resolveDropRank(filtered, 6, 0), 5);
      assert.equal(resolveDropRank(filtered, 6, 7), 6);
    });
  });

  it("drops in front of a visible playing row in a collapsed group", () => {
    // header, collapsed member, playing row, collapsed member, collapsed end marker, Y
    const playing = rows("v c v c c v");
    assert.equal(resolveDropRank(playing, 2, 6), 2);
    assert.equal(resolveDropRank(playing, 2, 0), 2);
    assert.equal(resolveDropRank(playing, 5, 0), 5);
  });

  describe("for a block that must not enter a group", () => {
    it("returns null for slots inside an expanded group", () => {
      // X, header, two members, end marker, Y
      const expanded = rows("v v v! v! v! v");
      assert.equal(resolveDropRank(expanded, 2, 0), null);
      assert.equal(resolveDropRank(expanded, 3, 6), null);
      assert.equal(resolveDropRank(expanded, 4, 0), null);
      assert.equal(resolveDropRank(expanded, 5, 0), 5);
      assert.equal(resolveDropRank(expanded, 1, 6), 1);
    });

    it("returns null when filter-hidden members leave no boundary", () => {
      // X, header, hidden member, end marker, Y
      const filtered = rows("v v h! v! v");
      assert.equal(resolveDropRank(filtered, 3, 0), null);
      assert.equal(resolveDropRank(filtered, 3, 5), null);
    });

    it("keeps only the boundaries outside a collapsed group", () => {
      // X, header, collapsed member, collapsed end marker, filter-hidden row, Y
      const mixed = rows("v v c! c! h v");
      assert.equal(resolveDropRank(mixed, 5, 0), 4);
      assert.equal(resolveDropRank(mixed, 5, 6), 5);
    });
  });
});

describe("sectionAppendRank", () => {
  const closed = ["x", start("g"), "a", "b", end("g"), "y"];

  it("lands in front of the end marker", () => {
    assert.equal(sectionAppendRank(closed, 1, new Set()), 4);
  });

  it("does not count moving lines in front of the target", () => {
    assert.equal(sectionAppendRank(closed, 1, new Set([0])), 3);
    assert.equal(sectionAppendRank(closed, 1, new Set([2])), 3);
    assert.equal(sectionAppendRank(closed, 1, new Set([0, 3])), 2);
    assert.equal(sectionAppendRank(closed, 1, new Set([5])), 4);
  });

  it("lands behind the last member without an end marker", () => {
    const open = ["x", start("g"), "a", "b", SIDE, "y"];
    assert.equal(sectionAppendRank(open, 1, new Set()), 4);
    assert.equal(sectionAppendRank(open, 1, new Set([0])), 3);
    assert.equal(sectionAppendRank(open, 1, new Set([2])), 3);
    assert.equal(sectionAppendRank(open, 1, new Set([5])), 4);
  });

  it("appends to an open group at the end of the list", () => {
    assert.equal(sectionAppendRank(["x", start("g"), "a"], 1, new Set([0])), 2);
  });

  it("appends to an empty group", () => {
    assert.equal(sectionAppendRank(["x", start("g"), end("g"), "y"], 1, new Set([0])), 1);
    assert.equal(sectionAppendRank(["x", start("g"), end("g"), "y"], 1, new Set([3])), 2);
    assert.equal(sectionAppendRank(["x", start("g")], 1, new Set([0])), 1);
  });
});
