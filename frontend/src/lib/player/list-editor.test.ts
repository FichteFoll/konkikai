import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { createListEditor, type ListState, type PlaylistOp } from "./list-editor.ts";
import { pathToMediaItem } from "./playlist-items.ts";

const START = `${"-".repeat(25)}[s]${"-".repeat(25)}`;
const END = `${"-".repeat(25)}[/s]${"-".repeat(26)}`;

/** Editor over an in-memory list that records what it sends and which hooks it calls. */
function editorOf(
  paths: string[],
  currentIndex = 0,
  rowPlayed?: (state: ListState, index: number) => boolean,
) {
  const io = {
    state: {
      playlistPaths: paths,
      playlist: paths.map(pathToMediaItem),
      currentIndex,
    } as ListState,
    ops: [] as PlaylistOp[][],
    full: [] as string[][],
    indexChanges: [] as number[],
    added: 0,
  };
  const editor = createListEditor({
    get: () => io.state,
    set: (next) => {
      io.state = next;
    },
    sendOps: (ops) => io.ops.push(ops),
    sendFull: (paths) => io.full.push(paths),
    onIndexChanged: (index) => io.indexChanges.push(index),
    onAdded: () => {
      io.added += 1;
    },
    rowPlayed,
  });
  return { editor, io };
}

function idOf(state: ListState, path: string): string {
  return state.playlist[state.playlistPaths.indexOf(path)]!.id;
}

describe("createListEditor", () => {
  it("reorderMany sends a move_paths op", () => {
    const { editor, io } = editorOf(["a", "b", "c"]);
    editor.reorderMany([idOf(io.state, "a")], 2);
    assert.deepEqual(io.state.playlistPaths, ["b", "c", "a"]);
    assert.deepEqual(io.ops, [[{ op: "move_paths", paths: ["a"], to: 2 }]]);
  });

  it("moveWithSections sends a full replace", () => {
    const { editor, io } = editorOf([START, "a", END, "b"]);
    editor.moveWithSections([idOf(io.state, START), idOf(io.state, "a"), idOf(io.state, END)], 1);
    assert.deepEqual(io.state.playlistPaths, ["b", START, "a", END]);
    assert.deepEqual(io.full, [["b", START, "a", END]]);
    assert.deepEqual(io.ops, []);
  });

  it("insertSection wraps rows and sends a full replace", () => {
    const { editor, io } = editorOf(["a", "b"]);
    assert.equal(editor.insertSection("s", [idOf(io.state, "b")]), true);
    assert.equal(io.state.playlistPaths.length, 4);
    assert.equal(io.state.playlistPaths[0], "a");
    assert.equal(io.state.playlistPaths[2], "b");
    assert.deepEqual(io.full, [io.state.playlistPaths]);
    assert.equal(editor.insertSection("  ", [idOf(io.state, "a")]), false);
  });

  it("removeMany sends one remove op and returns the rows", () => {
    const { editor, io } = editorOf(["a", "b", "c"], 2);
    const rows = editor.removeMany([idOf(io.state, "a"), idOf(io.state, "b")]);
    assert.deepEqual(rows, [
      { index: 0, path: "a" },
      { index: 1, path: "b" },
    ]);
    assert.deepEqual(io.state.playlistPaths, ["c"]);
    assert.deepEqual(io.ops, [[{ op: "remove", paths: ["a", "b"] }]]);
    assert.deepEqual(io.indexChanges, [0]);
    assert.equal(editor.removeMany(["unknown"]), null);
  });

  it("restoreRows sends add ops with at and calls the hooks", () => {
    const { editor, io } = editorOf(["b", "d"], 1);
    editor.restoreRows([
      { index: 0, path: "a" },
      { index: 2, path: "c" },
    ]);
    assert.deepEqual(io.state.playlistPaths, ["a", "b", "c", "d"]);
    assert.deepEqual(io.ops, [
      [
        { op: "add", paths: ["a"], at: 0 },
        { op: "add", paths: ["c"], at: 2 },
      ],
    ]);
    assert.deepEqual(io.indexChanges, [3]);
    assert.equal(io.added, 1);
  });

  it("add sends an add op and calls onAdded", () => {
    const { editor, io } = editorOf(["a"]);
    assert.equal(editor.add(" b ")?.source, "b");
    assert.deepEqual(io.state.playlistPaths, ["a", "b"]);
    assert.deepEqual(io.ops, [[{ op: "add", paths: ["b"] }]]);
    assert.equal(io.added, 1);
    assert.equal(editor.add("a"), null);
  });

  it("insertAt sends a full replace", () => {
    const { editor, io } = editorOf(["a", "c"]);
    assert.equal(editor.insertAt(1, "b")?.source, "b");
    assert.deepEqual(io.full, [["a", "b", "c"]]);
    assert.deepEqual(io.ops, []);
    assert.equal(io.added, 1);
  });

  it("placeAt moves an already listed path with move_paths", () => {
    const { editor, io } = editorOf(["a", "b", "c"]);
    assert.equal(editor.placeAt(1, "c"), "moved");
    assert.deepEqual(io.state.playlistPaths, ["a", "c", "b"]);
    assert.deepEqual(io.ops, [[{ op: "move_paths", paths: ["c"], to: 1 }]]);
    assert.equal(editor.placeAt(1, "d"), "added");
    assert.deepEqual(io.full, [["a", "d", "c", "b"]]);
  });

  it("addAfterRow adds below an unplayed row and at the end after a played one", () => {
    const { editor, io } = editorOf(["a", "b", "c"], 1);
    assert.equal(editor.addAfterRow(idOf(io.state, "b"), "b2"), "added");
    assert.deepEqual(io.state.playlistPaths, ["a", "b", "b2", "c"]);
    assert.equal(editor.addAfterRow(idOf(io.state, "a"), "a2"), "added");
    assert.deepEqual(io.state.playlistPaths, ["a", "b", "b2", "c", "a2"]);
    assert.deepEqual(io.ops, [[{ op: "add", paths: ["a2"] }]]);
  });

  it("addAfterRow asks rowPlayed whether a row was played", () => {
    const { editor, io } = editorOf(["a", "b", "c"], -1, (_, index) => index === 0);
    assert.equal(editor.addAfterRow(idOf(io.state, "a"), "a2"), "added");
    assert.deepEqual(io.state.playlistPaths, ["a", "b", "c", "a2"]);
    assert.equal(editor.addAfterRow(idOf(io.state, "b"), "b2"), "added");
    assert.deepEqual(io.state.playlistPaths, ["a", "b", "b2", "c", "a2"]);
  });

  it("updateItem sends a replace op, and removes the row when blank", () => {
    const { editor, io } = editorOf(["a", "b"]);
    editor.updateItem(idOf(io.state, "a"), " x ");
    assert.deepEqual(io.state.playlistPaths, ["x", "b"]);
    assert.deepEqual(io.ops, [[{ op: "replace", old: "a", new: "x" }]]);
    assert.equal(io.added, 1);
    editor.updateItem(idOf(io.state, "b"), "  ");
    assert.deepEqual(io.state.playlistPaths, ["x"]);
    assert.deepEqual(io.ops[1], [{ op: "remove", paths: ["b"] }]);
  });

  it("renameSection sends replace ops for both markers", () => {
    const { editor, io } = editorOf([START, "a", END]);
    assert.equal(editor.renameSection(idOf(io.state, START), "t"), true);
    const [ops] = io.ops;
    assert.equal(ops?.length, 2);
    assert.ok(ops?.every((op) => op.op === "replace"));
    assert.deepEqual(
      ops?.map((op) => op.new),
      [io.state.playlistPaths[0], io.state.playlistPaths[2]],
    );
    assert.match(io.state.playlistPaths[0]!, /\[t\]/);
    assert.equal(editor.renameSection(idOf(io.state, "a"), "u"), false);
  });
});
