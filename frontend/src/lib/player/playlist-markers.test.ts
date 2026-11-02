import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  formatPlaylistMarker,
  moveSection,
  parsePlaylistMarker,
  playlistSections,
  renameSectionMarker,
  sectionBlock,
  sectionDropTargets,
  sectionEnds,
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
    assert.deepEqual(playlistSections(lines), [
      null,
      null,
      1,
      null,
      null,
      null,
      5,
      null,
      null,
    ]);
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

describe("sectionDropTargets", () => {
  const lines = [
    "a.mkv",
    `${SIDE}[moved]${SIDE}`,
    "b.mkv",
    `${SIDE}[/moved]${SIDE}`,
    `${SIDE}[other]${SIDE}`,
    "c.mkv",
    `${SIDE}[/other]${SIDE}`,
    "d.mkv",
  ];

  it("keeps a closed section out of other sections", () => {
    const canDrop = sectionDropTargets(lines, 1);
    assert.deepEqual(
      [0, 4, 5, 6, 7, 8].map(canDrop),
      [true, true, false, false, true, true],
    );
  });

  it("drops an unclosed section only in front of markers", () => {
    const unclosed = ["a.mkv", `${SIDE}[moved]${SIDE}`, "b.mkv", `${SIDE}${SIDE}`, "c.mkv"];
    const canDrop = sectionDropTargets(unclosed, 1);
    assert.deepEqual([0, 3, 4, 5].map(canDrop), [false, true, false, true]);
  });
});

describe("moveSection", () => {
  const lines = [
    `${SIDE}[above]${SIDE}`,
    "a.mkv",
    `${SIDE}[moved]${SIDE}`,
    "b.mkv",
    `${SIDE}[/moved]${SIDE}`,
    "c.mkv",
  ];
  const closer = `${SIDE}[/above]${SIDE}-`;

  it("closes the section that ended at the moved section", () => {
    assert.deepEqual(moveSection(lines, 2, 0), [2, 3, 4, 0, 1, closer, 5]);
    assert.deepEqual(moveSection(lines, 2, 3), [0, 1, closer, 5, 2, 3, 4]);
  });

  it("adds no closing marker when the section stays or no rows follow it", () => {
    assert.deepEqual(moveSection(lines, 2, 2), [0, 1, 2, 3, 4, 5]);
    assert.deepEqual(moveSection(lines.slice(0, 5), 2, 0), [2, 3, 4, 0, 1]);
  });

  it("moves a section below a closed one unchanged", () => {
    const closed = [...lines.slice(0, 2), `${SIDE}[/above]${SIDE}`, ...lines.slice(2)];
    assert.deepEqual(moveSection(closed, 3, 0), [3, 4, 5, 0, 1, 2, 6]);
  });
});

describe("wrapInSection", () => {
  const start = `${SIDE}[section]${SIDE}`;
  const end = `${SIDE}[/section]${SIDE}-`;

  it("moves the selection into a section at the first selected line", () => {
    const lines = ["a.mkv", "b.mkv", "c.mkv", "d.mkv"];
    assert.deepEqual(wrapInSection(lines, new Set([1, 3]), " section "), [
      0,
      start,
      1,
      3,
      end,
      2,
    ]);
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
