import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  insertPath,
  moveRow,
  moveRowsTo,
  moveRowsToEnd,
  listedPathIndex,
  nextEpisodeGoesToEnd,
  nextEpisodeInsertIndex,
  playRowsNext,
  removeRows,
  renameSection,
  restoreRows,
  type PlaylistState,
} from "./playlist-edits.ts";
import { pathToMediaItem } from "./playlist-items.ts";

const SEP = "-".repeat(50);
const START = `${"-".repeat(25)}[s]${"-".repeat(25)}`;
const END = `${"-".repeat(25)}[/s]${"-".repeat(26)}`;

function state(paths: string[], currentIndex = 0): PlaylistState {
  return { playlistPaths: paths, playlist: paths.map(pathToMediaItem), currentIndex };
}

function current(next: PlaylistState): string | undefined {
  return next.playlistPaths[next.currentIndex];
}

describe("moveRow", () => {
  it("keeps the current index on the playing row", () => {
    const next = moveRow(state(["a", "b", "c"], 1), 0, 2)!;
    assert.deepEqual(next.playlistPaths, ["b", "c", "a"]);
    assert.equal(current(next), "b");
  });

  it("ignores out of range and no-op moves", () => {
    assert.equal(moveRow(state(["a", "b"]), 0, 0), null);
    assert.equal(moveRow(state(["a", "b"]), 0, 2), null);
  });
});

describe("playRowsNext", () => {
  it("inserts after the playing row without a separator", () => {
    const move = playRowsNext(state(["a", "b", "c", "d"], 1), ["d"])!;
    assert.deepEqual(move.next.playlistPaths, ["a", "b", "d", "c"]);
    assert.deepEqual(move.paths, ["d"]);
    assert.equal(move.to, 2);
  });

  it("parks rows from below the separator above it", () => {
    const move = playRowsNext(state(["a", "b", SEP, "c", "d"]), ["d", "c"])!;
    assert.deepEqual(move.next.playlistPaths, ["a", "b", "c", "d", SEP]);
    assert.equal(move.to, 2);
  });

  it("queues rows at the end of the playing row's section", () => {
    const move = playRowsNext(state(["a", START, "b", "c", END, "d"], 2), ["a", "d"])!;
    assert.deepEqual(move.next.playlistPaths, [START, "b", "c", "a", "d", END]);
    assert.equal(current(move.next), "b");
  });

  it("queues rows at the end of the playlist below the last marker", () => {
    const move = playRowsNext(state(["a", SEP, "b", "c"], 2), ["a"])!;
    assert.deepEqual(move.next.playlistPaths, [SEP, "b", "c", "a"]);
  });

  it("plays rows within the playing row's section next", () => {
    const move = playRowsNext(state([SEP, "a", "b", "c", SEP + "-"], 1), ["c"])!;
    assert.deepEqual(move.next.playlistPaths, [SEP, "a", "c", "b", SEP + "-"]);
  });

  it("plays rows above the separator next", () => {
    const move = playRowsNext(state(["a", "b", "c", SEP, "d"]), ["c"])!;
    assert.deepEqual(move.next.playlistPaths, ["a", "c", "b", SEP, "d"]);
  });

  it("leaves the playing row and unchanged orders alone", () => {
    assert.equal(playRowsNext(state(["a", "b"]), ["a"]), null);
    assert.equal(playRowsNext(state(["a", "b"]), ["b"]), null);
  });
});

describe("moveRowsToEnd and moveRowsTo", () => {
  it("moves rows as one block in playlist order", () => {
    const move = moveRowsToEnd(state(["a", "b", "c", "d"], 2), ["b", "a"])!;
    assert.deepEqual(move.next.playlistPaths, ["c", "d", "a", "b"]);
    assert.equal(current(move.next), "c");
    assert.equal(move.to, 2);
  });

  it("clamps the destination", () => {
    const move = moveRowsTo(state(["a", "b", "c"]), ["a"], 9)!;
    assert.deepEqual(move.next.playlistPaths, ["b", "c", "a"]);
  });
});

describe("removeRows", () => {
  it("takes the closing marker of a removed section along", () => {
    const removal = removeRows(state(["a", START, "b", END, "c"], 4), [START])!;
    assert.deepEqual(removal.removed, [START, END]);
    assert.deepEqual(removal.next.playlistPaths, ["a", "b", "c"]);
    assert.equal(current(removal.next), "c");
  });

  it("moves the current index to the next row when the playing row is removed", () => {
    const removal = removeRows(state(["a", "b", "c"], 2), ["c"])!;
    assert.equal(removal.next.currentIndex, 1);
    assert.equal(removeRows(state(["a"]), ["x"]), null);
  });
});

describe("restoreRows", () => {
  function roundTrip(paths: string[], ids: string[], currentIndex = 0) {
    const removal = removeRows(state(paths, currentIndex), ids)!;
    return restoreRows(removal.next, removal.rows)?.next;
  }

  it("puts a middle row back", () => {
    assert.deepEqual(roundTrip(["a", "b", "c"], ["b"])?.playlistPaths, ["a", "b", "c"]);
  });

  it("puts two non-adjacent rows back", () => {
    const paths = ["a", "b", "c", "d", "e"];
    assert.deepEqual(roundTrip(paths, ["b", "d"])?.playlistPaths, paths);
  });

  it("puts a section back with its members and closing marker", () => {
    const paths = ["a", START, "b", END, "c"];
    const removal = removeRows(state(paths), [START, "b"])!;
    assert.deepEqual(removal.rows, [
      { index: 1, path: START },
      { index: 2, path: "b" },
      { index: 3, path: END },
    ]);
    assert.deepEqual(restoreRows(removal.next, removal.rows)?.next.playlistPaths, paths);
  });

  it("keeps the current index on the playing row", () => {
    const next = roundTrip(["a", "b", "c", "d"], ["a", "b"], 3);
    assert.equal(next?.currentIndex, 3);
    assert.equal(next && current(next), "d");
  });

  it("skips paths that are listed again", () => {
    const removal = removeRows(state(["a", "b", "c", "d"]), ["b", "c"])!;
    const restore = restoreRows(state(["a", "d", "c"]), removal.rows);
    assert.deepEqual(restore?.next.playlistPaths, ["a", "b", "d", "c"]);
    assert.deepEqual(restore?.inserted, [{ index: 1, path: "b" }]);
  });

  it("clamps indices beyond a shortened playlist to the end", () => {
    const removal = removeRows(state(["a", "b", "c", "d", "e"]), ["d", "e"])!;
    const restore = restoreRows(state(["a"]), removal.rows);
    assert.deepEqual(restore?.next.playlistPaths, ["a", "d", "e"]);
    assert.deepEqual(restore?.inserted, [
      { index: 1, path: "d" },
      { index: 2, path: "e" },
    ]);
  });

  it("returns null when every path is listed again", () => {
    const removal = removeRows(state(["a", "b", "c"]), ["b"])!;
    assert.equal(restoreRows(state(["a", "c", "b"]), removal.rows), null);
  });
});

describe("insertPath", () => {
  it("rejects blank input and duplicates", () => {
    const s = state(["/media/a.mkv", "https://youtu.be/x"]);
    assert.equal(insertPath(s, 0, "  "), null);
    assert.equal(insertPath(s, 0, "/other/a.mkv"), null);
    assert.equal(insertPath(s, 0, "https://youtu.be/x"), null);
  });

  it("inserts the trimmed path at the clamped index", () => {
    const insertion = insertPath(state(["a"]), 5, " b ")!;
    assert.equal(insertion.path, "b");
    assert.deepEqual(insertion.next.playlistPaths, ["a", "b"]);
    assert.equal(insertion.item.source, "b");
  });
});

describe("nextEpisodeInsertIndex", () => {
  it("inserts below an unplayed row", () => {
    assert.equal(nextEpisodeInsertIndex(3, false, 6), 4);
  });

  it("appends for a played row", () => {
    assert.equal(nextEpisodeInsertIndex(0, true, 6), 6);
  });
});

describe("nextEpisodeGoesToEnd", () => {
  it("holds for a played row and for the last one", () => {
    assert.equal(nextEpisodeGoesToEnd(0, true, 6), true);
    assert.equal(nextEpisodeGoesToEnd(5, false, 6), true);
  });

  it("does not hold for an unplayed row with others below it", () => {
    assert.equal(nextEpisodeGoesToEnd(3, false, 6), false);
  });
});

describe("listedPathIndex", () => {
  it("finds a local file by its basename", () => {
    assert.equal(listedPathIndex(["a.mkv", "/media/b.mkv"], "b.mkv"), 1);
  });

  it("returns -1 for a path that is not listed", () => {
    assert.equal(listedPathIndex(["a.mkv"], "b.mkv"), -1);
  });
});

describe("renameSection", () => {
  it("renames the start and the closing marker", () => {
    const rename = renameSection(state([START, "a", END]), START, "t")!;
    assert.equal(rename.ops.length, 2);
    assert.match(rename.next.playlistPaths[0]!, /\[t\]/);
    assert.match(rename.next.playlistPaths[2]!, /\[\/t\]/);
  });

  it("refuses rows that do not start a section", () => {
    assert.equal(renameSection(state(["a"]), "a", "t"), null);
  });
});
