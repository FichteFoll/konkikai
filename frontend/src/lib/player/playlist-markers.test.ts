import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  formatPlaylistMarker,
  isQueueAction,
  isQueueActionForAppended,
  markerInsertIndex,
  moveWithSections,
  parsePlaylistMarker,
  playlistRegion,
  playlistSections,
  queueActionsByRow,
  renameSectionMarker,
  sectionBlock,
  sectionDropTargets,
  sectionEnds,
  withSectionBlocks,
  wrapInSection,
} from "./playlist-markers.ts";

const SIDE = "-".repeat(25);

describe("parsePlaylistMarker", () => {
  it("ignores media lines and short dash runs", () => {
    assert.equal(parsePlaylistMarker("episode-01.mkv"), null);
    assert.equal(parsePlaylistMarker("---------"), null);
  });

  it("recognizes plain separators", () => {
    assert.deepEqual(parsePlaylistMarker("----------"), { kind: "separator" });
    assert.deepEqual(parsePlaylistMarker(`${SIDE}[]${SIDE}`), { kind: "separator" });
  });

  it("recognizes section starts and ends", () => {
    assert.deepEqual(parsePlaylistMarker(`${SIDE}[section]${SIDE}`), {
      kind: "section",
      name: "section",
    });
    assert.deepEqual(parsePlaylistMarker(`${SIDE}[/section]${SIDE}`), {
      kind: "sectionEnd",
      name: "section",
    });
  });
});

describe("formatPlaylistMarker", () => {
  it("writes sections and separators", () => {
    assert.equal(formatPlaylistMarker(" section ", []), `${SIDE}[section]${SIDE}`);
    assert.equal(formatPlaylistMarker("", []), `${SIDE}${SIDE}`);
  });

  it("strips brackets from the name", () => {
    assert.equal(formatPlaylistMarker("[a]", []), `${SIDE}[a]${SIDE}`);
  });

  it("pads until no marker has as many hyphens", () => {
    const existing = [`${SIDE}[a-b]${SIDE}`, `${SIDE}${SIDE}-`, "a-b-c.mkv"];
    assert.equal(formatPlaylistMarker("c", existing), `${SIDE}[c]${SIDE}--`);
  });
});

describe("renameSectionMarker", () => {
  it("replaces the name of starts and ends, keeping the hyphens", () => {
    assert.equal(renameSectionMarker(`${SIDE}[a]${SIDE}-`, " b "), `${SIDE}[b]${SIDE}-`);
    assert.equal(renameSectionMarker(`${SIDE}[/a]${SIDE}`, "b"), `${SIDE}[/b]${SIDE}`);
  });

  it("drops brackets and leading slashes from the name", () => {
    assert.equal(renameSectionMarker(`${SIDE}[a]${SIDE}`, "/[b]"), `${SIDE}[b]${SIDE}`);
  });
});

describe("playlistSections", () => {
  it("assigns lines to the enclosing section", () => {
    const lines = [
      "a.mkv",
      `${SIDE}[section]${SIDE}`,
      "b.mkv",
      `${SIDE}[/section]${SIDE}`,
      "c.mkv",
      `${SIDE}[x]${SIDE}`,
      "d.mkv",
      `${SIDE}${SIDE}`,
      "e.mkv",
    ];
    assert.deepEqual(playlistSections(lines), [null, null, 1, null, null, null, 5, null, null]);
  });
});

describe("sectionEnds", () => {
  it("maps closing markers of open sections to their start", () => {
    const lines = [
      `${SIDE}[/section]${SIDE}`,
      `${SIDE}[section]${SIDE}`,
      "a.mkv",
      `${SIDE}[/section]${SIDE}`,
      `${SIDE}[/section]${SIDE}-`,
      `${SIDE}[other]${SIDE}`,
      `${SIDE}[/other]${SIDE}`,
    ];
    assert.deepEqual(
      sectionEnds(lines),
      new Map([
        [3, 1],
        [6, 5],
      ]),
    );
  });
});

describe("sectionBlock", () => {
  it("collects the markers and rows of a section", () => {
    const lines = [
      "a.mkv",
      `${SIDE}[section]${SIDE}`,
      "b.mkv",
      "c.mkv",
      `${SIDE}[/section]${SIDE}`,
      "d.mkv",
    ];
    assert.deepEqual(sectionBlock(lines, 1), [1, 2, 3, 4]);
  });

  it("ends an unclosed section at the next marker", () => {
    const lines = [`${SIDE}[section]${SIDE}`, "a.mkv", `${SIDE}${SIDE}`, "b.mkv"];
    assert.deepEqual(sectionBlock(lines, 0), [0, 1]);
  });
});

describe("withSectionBlocks", () => {
  it("adds the rows and closing markers of selected sections", () => {
    const lines = ["a.mkv", `${SIDE}[s]${SIDE}`, "b.mkv", `${SIDE}[/s]${SIDE}`, "c.mkv"];
    assert.deepEqual([...withSectionBlocks(lines, new Set([4, 1]))].sort(), [1, 2, 3, 4]);
    assert.deepEqual([...withSectionBlocks(lines, new Set([2]))], [2]);
  });
});

describe("markerInsertIndex", () => {
  it("adds markers below the section of a row instead of inside it", () => {
    const lines = ["a.mkv", `${SIDE}[s]${SIDE}`, "b.mkv", `${SIDE}[/s]${SIDE}`, "c.mkv"];
    assert.deepEqual(
      [0, 1, 2, 4].map((i) => markerInsertIndex(lines, i)),
      [1, 4, 4, 5],
    );
  });
});

describe("sectionDropTargets", () => {
  it("allows slots in front of and behind sections, never inside them", () => {
    const lines = [
      "a.mkv",
      `${SIDE}[closed]${SIDE}`,
      "b.mkv",
      `${SIDE}[/closed]${SIDE}`,
      "c.mkv",
      `${SIDE}[open]${SIDE}`,
      "d.mkv",
      `${SIDE}${SIDE}`,
      "e.mkv",
    ];
    assert.deepEqual(
      lines
        .map((_, i) => i)
        .concat(lines.length)
        .map(sectionDropTargets(lines)),
      [true, true, false, false, true, true, false, true, true, true],
    );
  });
});

describe("moveWithSections", () => {
  const lines = [
    `${SIDE}[above]${SIDE}`,
    "a.mkv",
    `${SIDE}[moved]${SIDE}`,
    "b.mkv",
    `${SIDE}[/moved]${SIDE}`,
    "c.mkv",
  ];
  const moved = new Set([2, 3, 4]);
  const closeAbove = `${SIDE}[/above]${SIDE}-`;

  it("closes the section that ended at the moved section", () => {
    assert.deepEqual(moveWithSections(lines, moved, 0), [2, 3, 4, 0, 1, closeAbove, 5]);
    assert.deepEqual(moveWithSections(lines, moved, 3), [0, 1, closeAbove, 5, 2, 3, 4]);
  });

  it("adds no closing marker when the section stays or no rows follow it", () => {
    assert.deepEqual(moveWithSections(lines, moved, 2), [0, 1, 2, 3, 4, 5]);
    assert.deepEqual(moveWithSections(lines.slice(0, 5), moved, 0), [2, 3, 4, 0, 1]);
  });

  it("closes a moved section without a closing marker in front of loose rows", () => {
    const open = ["a.mkv", `${SIDE}[open]${SIDE}`, "b.mkv"];
    assert.deepEqual(moveWithSections(open, new Set([1, 2]), 0), [
      1,
      2,
      `${SIDE}[/open]${SIDE}-`,
      0,
    ]);
  });

  it("takes selected rows of other sections out of them", () => {
    const mixed = [...lines, `${SIDE}[other]${SIDE}`, "d.mkv", "e.mkv"];
    assert.deepEqual(moveWithSections(mixed, new Set([2, 3, 4, 8]), 0), [
      2,
      3,
      4,
      8,
      0,
      1,
      closeAbove,
      5,
      6,
      7,
    ]);
  });
});

describe("wrapInSection", () => {
  const start = `${SIDE}[section]${SIDE}`;
  const end = `${SIDE}[/section]${SIDE}-`;

  it("moves the selection into a section at the first selected line", () => {
    const lines = ["a.mkv", "b.mkv", "c.mkv", "d.mkv"];
    assert.deepEqual(wrapInSection(lines, new Set([1, 3]), " section "), [0, start, 1, 3, end, 2]);
  });

  it("leaves selected markers in place", () => {
    const lines = ["a.mkv", `${SIDE}${SIDE}`, "b.mkv"];
    // The existing separator already has 50 hyphens
    assert.deepEqual(wrapInSection(lines, new Set([0, 1, 2]), "section"), [
      `${start}-`,
      0,
      2,
      `${end}-`,
      1,
    ]);
  });

  it("creates an empty section at a position", () => {
    assert.deepEqual(wrapInSection(["a.mkv"], new Set(), "section", 1), [0, start, end]);
    assert.deepEqual(wrapInSection(["a.mkv"], new Set(), "section", 0), [start, end, 0]);
  });

  it("needs a selection or a position", () => {
    assert.equal(wrapInSection(["a.mkv"], new Set(), "section"), null);
  });
});

describe("play next queueing", () => {
  const sep = `${SIDE}${SIDE}`;
  const start = `${SIDE}[s]${SIDE}`;
  const end = `${SIDE}[/s]${SIDE}-`;
  const lines = ["a", "b", sep, "c", start, "d", "e", end, "f"];

  it("finds the region between the nearest markers", () => {
    assert.deepEqual(playlistRegion(lines, 0), [0, 2]);
    assert.deepEqual(playlistRegion(lines, 3), [3, 4]);
    assert.deepEqual(playlistRegion(lines, 6), [5, 7]);
    assert.deepEqual(playlistRegion(lines, 8), [8, 9]);
    assert.deepEqual(playlistRegion(lines, 3, new Set([4])), [3, 7]);
  });

  it("queues only rows outside of the playing row's region", () => {
    assert.equal(isQueueAction([1], lines, 0), false);
    assert.equal(isQueueAction([3], lines, 0), true);
    assert.equal(isQueueAction([6], lines, 5), false);
    assert.equal(isQueueAction([1], lines, 5), true);
    assert.equal(isQueueAction([8], lines, 5), true);
    assert.equal(isQueueAction([5], lines, 5), false);
    assert.equal(isQueueAction([1], lines, -1), false);
  });

  it("queues a selection when any row is outside of the region", () => {
    assert.equal(isQueueAction([0, 1], lines, 0), false);
    assert.equal(isQueueAction([1, 5], lines, 0), true);
    assert.equal(isQueueAction([], lines, 0), false);
  });

  it("queues appended rows when a marker follows the playing row", () => {
    assert.equal(isQueueActionForAppended(lines, 6), true);
    assert.equal(isQueueActionForAppended(lines, 8), false);
    assert.equal(isQueueActionForAppended(["a"], 0), false);
    assert.equal(isQueueActionForAppended([], 0), false);
  });

  it("computes the queue flag of every row in one pass", () => {
    const fixtures = [
      lines,
      ["a", "b", "c"],
      [sep, "a", sep],
      [start, "a", end, "b"],
      [],
      [sep],
      [sep, sep, "a"],
    ];
    for (const paths of fixtures) {
      for (let current = -1; current <= paths.length; current++) {
        const expected = paths.map((_, i) => isQueueAction([i], paths, current));
        assert.deepEqual(
          queueActionsByRow(paths, current),
          expected,
          `${paths.join("|")} @ ${current}`,
        );
      }
    }
  });
});
