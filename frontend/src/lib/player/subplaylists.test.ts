import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  actionErrorText,
  EMPTY_SUBPLAYLISTS,
  entryKey,
  parseSubplaylistsSnapshot,
  resolveSelectedList,
  subRowStates,
  type SubplaylistsSnapshot,
} from "./subplaylists.ts";

const PLAYED = `${"-".repeat(25)}[played]${"-".repeat(25)}`;
const PLAYED_END = `${"-".repeat(25)}[/played]${"-".repeat(25)}`;
const OTHER = `${"-".repeat(25)}[later]${"-".repeat(25)}`;
const OTHER_END = `${"-".repeat(25)}[/later]${"-".repeat(25)}`;

describe("entryKey", () => {
  // The shared table of the plan's "Entry identity" contract, asserted by the backend as well.
  const table: [string, string, boolean][] = [
    ["/media/a/Show - 01.mkv", "Show - 01.mkv", true],
    ["C:\\anime\\Show - 01.mkv", "/srv/Show - 01.mkv", true],
    ["https://x.org/v/1", "https://x.org/v/1", true],
    ["https://x.org/v/1", "https://x.org/v/1?t=2", false],
    ["user@host/dir/a.mkv", "a.mkv", false],
    [PLAYED, PLAYED, false],
  ];
  for (const [a, b, same] of table) {
    it(`${same ? "matches" : "does not match"} ${a} and ${b}`, () => {
      const key = entryKey(a);
      assert.equal(key !== null && key === entryKey(b), same);
    });
  }

  it("has no key for markers and blank entries", () => {
    assert.equal(entryKey(PLAYED), null);
    assert.equal(entryKey("  ----------"), null);
    assert.equal(entryKey("   "), null);
  });

  it("uses the base name of a local path, ignoring trailing separators and whitespace", () => {
    assert.equal(entryKey(" /media/a/Show - 01.mkv "), "Show - 01.mkv");
    assert.equal(entryKey("C:\\anime\\Show\\"), "Show");
  });

  it("keeps a network path as the stripped string", () => {
    assert.equal(entryKey(" https://x.org/v/1 "), "https://x.org/v/1");
    assert.equal(entryKey("user@host/dir/a.mkv"), "user@host/dir/a.mkv");
  });
});

describe("subRowStates", () => {
  const main = ["/m/ep1.mkv", "/m/ep2.mkv", "/m/ep3.mkv", "/m/ep4.mkv"];

  it("queues rows whose entry is in main at or after the current item", () => {
    const states = subRowStates(["ep1.mkv", "ep2.mkv", "ep3.mkv", "ep5.mkv"], main, 1);
    assert.deepEqual(states.mainIndex, [0, 1, 2, null]);
    assert.deepEqual(states.queued, [false, true, true, false]);
    assert.deepEqual(states.inPlayed, [false, false, false, false]);
  });

  it("queues a row whose entry is in main both above and after the current item", () => {
    const states = subRowStates(["ep1.mkv"], [...main, "/m/ep1.mkv"], 2);
    assert.deepEqual(states.mainIndex, [0]);
    assert.deepEqual(states.queued, [true]);
  });

  it("matches by base name across directories and separators", () => {
    const states = subRowStates(["C:\\dl\\ep4.mkv"], main, 0);
    assert.deepEqual(states.mainIndex, [3]);
    assert.deepEqual(states.queued, [true]);
  });

  it("treats every main row as at or after current without a current item", () => {
    const states = subRowStates(["ep1.mkv"], main, -1);
    assert.deepEqual(states.queued, [true]);
  });

  it("never queues a row in the played section, markers included", () => {
    const sub = [PLAYED, "ep2.mkv", PLAYED_END, "ep3.mkv"];
    const states = subRowStates(sub, main, 0);
    assert.deepEqual(states.inPlayed, [true, true, true, false]);
    assert.deepEqual(states.queued, [false, false, false, true]);
    assert.deepEqual(states.mainIndex, [null, 1, null, 2]);
  });

  it("uses the first section named played only", () => {
    const sub = [OTHER, "ep2.mkv", OTHER_END, PLAYED, "ep3.mkv", PLAYED_END, PLAYED, "ep4.mkv"];
    const states = subRowStates(sub, main, 0);
    assert.deepEqual(states.inPlayed, [false, false, false, true, true, true, false, false]);
    assert.deepEqual(states.queued, [false, true, false, false, false, false, false, true]);
  });

  it("never queues markers, even when main holds the same line", () => {
    const states = subRowStates([OTHER, "ep2.mkv", OTHER_END], [OTHER, "ep2.mkv", OTHER_END], 0);
    assert.deepEqual(states.mainIndex, [null, 1, null]);
    assert.deepEqual(states.queued, [false, true, false]);
  });
});

describe("parseSubplaylistsSnapshot", () => {
  it("reads a full payload", () => {
    const parsed = parseSubplaylistsSnapshot({
      state: "ready",
      reason: null,
      room: "anime",
      persistent: false,
      max_room_name_length: 40,
      has_metadata: true,
      lists: [
        { id: "042", name: "Cozy" },
        { id: "917", name: "Isekai backlog" },
      ],
      played_rule: { position_percent: 80.0, played_percent: 30.5 },
      contents: {
        "042": {
          playlist: ["a.mkv", "b.mkv"],
          displays: {
            "a.mkv": { title: "A", episode: 1, episodeTitle: null, year: null, kind: null },
            "b.mkv": null,
          },
        },
      },
      loading: ["917"],
    });
    const expected: SubplaylistsSnapshot = {
      state: "ready",
      reason: null,
      room: "anime",
      persistent: false,
      maxRoomNameLength: 40,
      hasMetadata: true,
      lists: [
        { id: "042", name: "Cozy" },
        { id: "917", name: "Isekai backlog" },
      ],
      playedRule: { positionPercent: 80, playedPercent: 30.5 },
      contents: {
        "042": {
          playlist: ["a.mkv", "b.mkv"],
          displays: {
            "a.mkv": { title: "A", episode: 1, episodeTitle: null, year: null, kind: null },
            "b.mkv": null,
          },
        },
      },
      loading: ["917"],
    };
    assert.deepEqual(parsed, expected);
  });

  it("keeps the disabled reason", () => {
    const parsed = parseSubplaylistsSnapshot({ state: "disabled", reason: "room_name_too_long" });
    assert.equal(parsed.state, "disabled");
    assert.equal(parsed.reason, "room_name_too_long");
  });

  it("falls back to the empty snapshot for malformed parts", () => {
    const parsed = parseSubplaylistsSnapshot({
      state: "exploded",
      reason: 3,
      room: null,
      persistent: "yes",
      max_room_name_length: "35",
      has_metadata: 1,
      lists: [{ id: "042", name: "Cozy" }, { id: 42, name: "x" }, { id: "917" }, "junk"],
      played_rule: { position_percent: "50" },
      contents: {
        "042": { playlist: ["a.mkv", 7], displays: "nope" },
        "917": "junk",
        "123": { displays: {} },
      },
      loading: ["917", 5],
    });
    assert.deepEqual(parsed, {
      ...EMPTY_SUBPLAYLISTS,
      lists: [{ id: "042", name: "Cozy" }],
      contents: { "042": { playlist: ["a.mkv"], displays: {} } },
      loading: ["917"],
    });
  });

  it("returns the empty snapshot for a non-object", () => {
    assert.deepEqual(parseSubplaylistsSnapshot(null), EMPTY_SUBPLAYLISTS);
    assert.deepEqual(parseSubplaylistsSnapshot([1, 2]), EMPTY_SUBPLAYLISTS);
  });
});

describe("resolveSelectedList", () => {
  const ready: SubplaylistsSnapshot = {
    ...EMPTY_SUBPLAYLISTS,
    state: "ready",
    lists: [{ id: "042", name: "Cozy" }],
  };

  it("keeps a listed id", () => {
    assert.equal(resolveSelectedList("042", ready), "042");
  });

  it("falls back to main for a list that is gone, or nothing stored", () => {
    assert.equal(resolveSelectedList("917", ready), "main");
    assert.equal(resolveSelectedList(null, ready), "main");
    assert.equal(resolveSelectedList("042", EMPTY_SUBPLAYLISTS), "main");
  });

  it("keeps the stored id while the metadata is still connecting", () => {
    const connecting = { ...EMPTY_SUBPLAYLISTS, state: "connecting" as const };
    assert.equal(resolveSelectedList("917", connecting), "917");
  });

  it("keeps main as main", () => {
    assert.equal(resolveSelectedList("main", ready), "main");
  });
});

describe("actionErrorText", () => {
  const texts: [string, string][] = [
    ["invalid_name", "A name needs 1 to 60 characters on one line"],
    ["invalid_order", "The sub-playlists changed meanwhile, try again"],
    ["unknown_list", "This sub-playlist no longer exists"],
    ["id_taken", "Could not restore: another sub-playlist took its place"],
    ["unavailable", "Sub-playlists are not available right now"],
    ["subplaylist_unavailable", "Could not reach the sub-playlist's room, try again"],
  ];
  for (const [code, text] of texts) {
    it(`explains ${code}`, () => {
      assert.equal(actionErrorText(code), text);
    });
  }

  it("names an unknown code", () => {
    assert.equal(actionErrorText("bogus"), "The sub-playlist change failed (bogus)");
  });
});
