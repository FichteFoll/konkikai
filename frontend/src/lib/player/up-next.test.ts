import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { UP_NEXT_LIMIT, upNext } from "./up-next.ts";

const SEPARATOR = "-".repeat(50);
const START = `${"-".repeat(25)}[Next]${"-".repeat(25)}`;
const END = `${"-".repeat(25)}[/Now]${"-".repeat(25)}`;
const UNTRUSTED = "https://untrusted.example/video";

const trustAll = () => false;
const isUntrusted = (path: string) => path === UNTRUSTED;

describe("upNext", () => {
  it("stops before a separator", () => {
    assert.deepEqual(upNext(["a", "b", SEPARATOR, "c"], 0, trustAll), {
      indices: [1],
      more: 0,
      end: { kind: "separator" },
    });
  });

  it("stops before a section start", () => {
    assert.deepEqual(upNext(["a", "b", START, "c"], 0, trustAll), {
      indices: [1],
      more: 0,
      end: { kind: "section", name: "Next" },
    });
  });

  it("stops before a section end", () => {
    assert.deepEqual(upNext(["a", "b", END, "c"], 0, trustAll), {
      indices: [1],
      more: 0,
      end: { kind: "sectionEnd", name: "Now" },
    });
  });

  it("stops at the end of the playlist", () => {
    assert.deepEqual(upNext(["a", "b", "c"], 0, trustAll), {
      indices: [1, 2],
      more: 0,
      end: { kind: "playlistEnd" },
    });
  });

  it("lists an untrusted URL as the first item and stops there", () => {
    assert.deepEqual(upNext(["a", UNTRUSTED, "c"], 0, isUntrusted), {
      indices: [1],
      more: 0,
      end: { kind: "untrusted" },
    });
  });

  it("lists an untrusted URL as a later item and stops there", () => {
    assert.deepEqual(upNext(["a", "b", UNTRUSTED, "c"], 0, isUntrusted), {
      indices: [1, 2],
      more: 0,
      end: { kind: "untrusted" },
    });
  });

  it("lists nothing when a marker directly follows the current item", () => {
    assert.deepEqual(upNext(["a", SEPARATOR, "b"], 0, trustAll), {
      indices: [],
      more: 0,
      end: { kind: "separator" },
    });
  });

  it("lists nothing when the current item is the last one", () => {
    assert.deepEqual(upNext(["a", "b"], 1, trustAll), {
      indices: [],
      more: 0,
      end: { kind: "playlistEnd" },
    });
  });

  it("caps the listed indices at the limit and counts the rest", () => {
    const paths = ["a", "b", "c", "d", "e", SEPARATOR, "f"];
    assert.deepEqual(upNext(paths, 0, trustAll, 2), {
      indices: [1, 2],
      more: 2,
      end: { kind: "separator" },
    });
  });

  it("uses UP_NEXT_LIMIT by default", () => {
    const paths = Array.from({ length: UP_NEXT_LIMIT + 4 }, (_, i) => `item-${i}`);
    const result = upNext(paths, 0, trustAll);
    assert.equal(result?.indices.length, UP_NEXT_LIMIT);
    assert.equal(result?.more, 3);
  });

  it("returns null without a valid current index", () => {
    assert.equal(upNext(["a", "b"], -1, trustAll), null);
    assert.equal(upNext(["a", "b"], 2, trustAll), null);
    assert.equal(upNext([], 0, trustAll), null);
  });
});
