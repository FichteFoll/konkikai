import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  actionErrorText,
  EMPTY_SUBPLAYLISTS,
  entryKey,
  parseSubplaylistsSnapshot,
  pullOps,
  pullOrder,
  pullPlan,
  resolveSelectedList,
  restoreRemovedOps,
  subplaylistAppendIndex,
  subplaylistBadges,
  subplaylistMemberships,
  subRowStates,
  transferIndices,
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

describe("subplaylistMemberships", () => {
  const cozy = { id: "1", name: "Cozy", paths: ["/s/ep1.mkv", "https://x.org/v/1"] };
  const backlog = { id: "2", name: "Isekai backlog", paths: [PLAYED, "ep2.mkv", PLAYED_END] };

  it("gives a row no sub-playlist holds no membership", () => {
    assert.deepEqual(subplaylistMemberships(["/m/ep9.mkv"], [cozy, backlog]), [[]]);
  });

  it("names a sub-playlist holding the entry unplayed", () => {
    assert.deepEqual(subplaylistMemberships(["https://x.org/v/1"], [cozy]), [
      [{ id: "1", name: "Cozy", played: false }],
    ]);
  });

  it("matches a local path by its base name in another directory", () => {
    assert.deepEqual(subplaylistMemberships(["C:\\dl\\ep1.mkv"], [cozy]), [
      [{ id: "1", name: "Cozy", played: false }],
    ]);
  });

  it("marks a sub-playlist holding the entry only in its played section as played", () => {
    assert.deepEqual(subplaylistMemberships(["/m/ep2.mkv"], [backlog]), [
      [{ id: "2", name: "Isekai backlog", played: true }],
    ]);
  });

  it("counts a sub-playlist holding the entry both unplayed and played as unplayed", () => {
    const both = { id: "3", name: "Both", paths: ["ep2.mkv", PLAYED, "/x/ep2.mkv", PLAYED_END] };
    assert.deepEqual(subplaylistMemberships(["/m/ep2.mkv"], [both]), [
      [{ id: "3", name: "Both", played: false }],
    ]);
  });

  it("lists the sub-playlists in the given tab order", () => {
    const later = { id: "4", name: "Later", paths: ["ep1.mkv"] };
    assert.deepEqual(subplaylistMemberships(["/m/ep1.mkv"], [later, cozy]), [
      [
        { id: "4", name: "Later", played: false },
        { id: "1", name: "Cozy", played: false },
      ],
    ]);
  });

  it("gives marker and blank rows no membership, even when a sub-playlist holds the line", () => {
    assert.deepEqual(subplaylistMemberships([PLAYED, "", "/m/ep2.mkv"], [backlog]), [
      [],
      [],
      [{ id: "2", name: "Isekai backlog", played: true }],
    ]);
  });
});

describe("subplaylistBadges", () => {
  const cozy = { id: "1", name: "Cozy", played: false };
  const backlog = { id: "2", name: "Isekai backlog", played: false };
  const later = { id: "3", name: "Later", played: false };

  it("shows no badge without memberships", () => {
    assert.deepEqual(subplaylistBadges([]), []);
  });

  it("names the one sub-playlist holding the entry", () => {
    assert.deepEqual(subplaylistBadges([cozy]), [
      { label: "Cozy", title: 'Also in the sub-playlist "Cozy"', played: false },
    ]);
  });

  it("names the first sub-playlist and counts the others", () => {
    assert.deepEqual(subplaylistBadges([cozy, backlog, later]), [
      {
        label: "Cozy +2",
        title: 'Also in the sub-playlists "Cozy", "Isekai backlog", "Later"',
        played: false,
      },
    ]);
  });

  it("puts the played sub-playlists into a second badge after the unplayed one", () => {
    assert.deepEqual(subplaylistBadges([{ ...cozy, played: true }, backlog]), [
      { label: "Isekai backlog", title: 'Also in the sub-playlist "Isekai backlog"', played: false },
      { label: "Cozy", title: 'Played in the sub-playlist "Cozy"', played: true },
    ]);
  });

  it("names every played sub-playlist in the played badge's title", () => {
    assert.deepEqual(subplaylistBadges([{ ...cozy, played: true }, { ...later, played: true }]), [
      { label: "Cozy +1", title: 'Played in the sub-playlists "Cozy", "Later"', played: true },
    ]);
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

describe("subplaylistAppendIndex", () => {
  const SEP = "----------";
  const withMarker = ["A.mkv", "B.mkv", "C.mkv", SEP, "D.mkv"];
  const plain = ["A.mkv", "B.mkv", "C.mkv"];

  it("puts next right after the playing row", () => {
    assert.equal(subplaylistAppendIndex(withMarker, 1, "next"), 2);
    assert.equal(subplaylistAppendIndex(plain, 1, "next"), 2);
  });

  it("queues at the end of the playing row's region", () => {
    assert.equal(subplaylistAppendIndex(withMarker, 1, "queue"), 3);
    assert.equal(subplaylistAppendIndex(plain, 1, "queue"), 3);
  });

  it("queues on auto only when a marker follows the playing row's region", () => {
    assert.equal(subplaylistAppendIndex(withMarker, 1, "auto"), 3);
    assert.equal(subplaylistAppendIndex(plain, 1, "auto"), 2);
    assert.equal(subplaylistAppendIndex(withMarker, 4, "auto"), 5);
  });

  it("appends without a current row", () => {
    for (const mode of ["next", "queue", "auto"] as const) {
      assert.equal(subplaylistAppendIndex(withMarker, -1, mode), 5);
      assert.equal(subplaylistAppendIndex(withMarker, 5, mode), 5);
      assert.equal(subplaylistAppendIndex([], 0, mode), 0);
    }
  });
});

describe("pullPlan", () => {
  const SEP = "----------";
  const main = ["A.mkv", "B.mkv", "C.mkv", SEP, "D.mkv"];

  it("adds entries missing from the main playlist at the append index", () => {
    assert.deepEqual(pullPlan(["/srv/X.mkv"], main, 1, "auto"), {
      add: ["/srv/X.mkv"],
      at: 3,
      move: [],
    });
    assert.deepEqual(pullPlan(["/srv/X.mkv"], main, 1, "next"), {
      add: ["/srv/X.mkv"],
      at: 2,
      move: [],
    });
  });

  it("moves an already queued copy instead of adding a second one", () => {
    // Counted in the main playlist without the moved row: A, B, C, SEP.
    assert.deepEqual(pullPlan(["/srv/D.mkv"], main, 1, "auto"), {
      add: [],
      at: 3,
      move: ["D.mkv"],
    });
  });

  it("moves a copy above the current row as well, as the main playlist holds no duplicates", () => {
    // Without A, B is the current row at 0 and its region ends at the marker.
    assert.deepEqual(pullPlan(["/srv/A.mkv"], main, 1, "auto"), {
      add: [],
      at: 2,
      move: ["A.mkv"],
    });
  });

  it("leaves the current row alone", () => {
    assert.deepEqual(pullPlan(["/srv/B.mkv"], main, 1, "next"), { add: [], at: 2, move: [] });
  });

  it("skips markers and entries listed twice", () => {
    assert.deepEqual(pullPlan([PLAYED, "/x/X.mkv", "X.mkv", PLAYED_END], main, 1, "next"), {
      add: ["/x/X.mkv"],
      at: 2,
      move: [],
    });
  });

  it("splits a mixed selection, keeping the order of each part", () => {
    assert.deepEqual(pullPlan(["/s/Y.mkv", "/srv/D.mkv", "/s/X.mkv"], main, 1, "auto"), {
      add: ["/s/Y.mkv", "/s/X.mkv"],
      at: 3,
      move: ["D.mkv"],
    });
  });

  it("appends without a current row", () => {
    assert.deepEqual(pullPlan(["/srv/X.mkv"], main, -1, "next"), {
      add: ["/srv/X.mkv"],
      at: 5,
      move: [],
    });
    assert.deepEqual(pullPlan(["/srv/X.mkv"], [], 0, "auto"), {
      add: ["/srv/X.mkv"],
      at: 0,
      move: [],
    });
  });
});

describe("pullOps", () => {
  it("sends one add with its index", () => {
    assert.deepEqual(pullOps({ add: ["X.mkv"], at: 3, move: [] }), [
      { op: "add", paths: ["X.mkv"], at: 3 },
    ]);
  });

  it("moves the copies first and adds behind them", () => {
    assert.deepEqual(pullOps({ add: ["X.mkv", "Y.mkv"], at: 3, move: ["D.mkv"] }), [
      { op: "move_paths", paths: ["D.mkv"], to: 3 },
      { op: "add", paths: ["X.mkv", "Y.mkv"], at: 4 },
    ]);
  });

  it("sends nothing for an empty plan", () => {
    assert.deepEqual(pullOps({ add: [], at: 2, move: [] }), []);
  });
});

describe("pullOrder", () => {
  const main = ["A.mkv", "B.mkv", "C.mkv", "----------", "D.mkv"];

  it("is the main playlist after the ops of the plan", () => {
    assert.deepEqual(pullOrder(main, { add: ["/s/X.mkv"], at: 3, move: ["D.mkv"] }), [
      0,
      1,
      2,
      4,
      "/s/X.mkv",
      3,
    ]);
    assert.deepEqual(pullOrder(main, { add: [], at: 2, move: ["A.mkv"] }), [1, 2, 0, 3, 4]);
  });
});

describe("restoreRemovedOps", () => {
  it("re-adds each entry at its former index, the main playlist first, ascending per list", () => {
    const ops = restoreRemovedOps([
      { list: "042", index: 3, path: "p3" },
      { list: "main", index: 5, path: "m5" },
      { list: "917", index: 2, path: "q2" },
      { list: "main", index: 1, path: "m1" },
      { list: "042", index: 0, path: "p0" },
    ]);
    assert.deepEqual(ops, [
      { op: "add", list: "main", paths: ["m1"], at: 1 },
      { op: "add", list: "main", paths: ["m5"], at: 5 },
      { op: "add", list: "042", paths: ["p0"], at: 0 },
      { op: "add", list: "042", paths: ["p3"], at: 3 },
      { op: "add", list: "917", paths: ["q2"], at: 2 },
    ]);
  });

  it("sends nothing when nothing was removed", () => {
    assert.deepEqual(restoreRemovedOps([]), []);
  });
});

describe("transferIndices", () => {
  const lines = [PLAYED, "ep1.mkv", PLAYED_END, "ep2.mkv", OTHER, "ep3.mkv", "ep4.mkv", OTHER_END];

  it("takes a selected section along with its rows and closing marker", () => {
    assert.deepEqual(transferIndices(lines, new Set([4])), [4, 5, 6, 7]);
  });

  it("keeps selected rows and plain markers in list order", () => {
    assert.deepEqual(transferIndices(lines, new Set([6, 3])), [3, 6]);
  });

  it("leaves the played section's markers behind, but not its selected rows", () => {
    assert.deepEqual(transferIndices(lines, new Set([0, 1, 2])), [1]);
  });
});
