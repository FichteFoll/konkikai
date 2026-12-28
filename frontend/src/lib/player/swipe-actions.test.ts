import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  clampSwipeOffset,
  DEFAULT_SWIPE_ACTIONS,
  parseSwipeAction,
  SWIPE_ACTION_OPTIONS,
  rowMenuStartsWithPlayback,
  swipeActionFor,
  swipeActionHelp,
  swipeActsOnSelection,
  swipeRevealLabel,
  type SwipeActionId,
  type SwipeDirection,
} from "./swipe-actions.ts";

const IDS: SwipeActionId[] = [
  "playNext",
  "toggleSelect",
  "remove",
  "playNow",
  "openAnilist",
  "addNextEpisode",
  "none",
];
const DIRECTIONS: SwipeDirection[] = ["left", "right"];

describe("defaults and options", () => {
  it("keeps today's actions as the defaults", () => {
    assert.deepEqual(DEFAULT_SWIPE_ACTIONS, { left: "remove", right: "playNext" });
  });

  it("offers every action once, in settings order", () => {
    assert.deepEqual(
      SWIPE_ACTION_OPTIONS.map((o) => o.value),
      IDS,
    );
    assert.deepEqual(
      SWIPE_ACTION_OPTIONS.map((o) => o.label),
      [
        "Play next / queue",
        "Select",
        "Remove",
        "Play now",
        "Open AniList",
        "Add next episode",
        "Nothing",
      ],
    );
  });
});

describe("parseSwipeAction", () => {
  for (const direction of DIRECTIONS) {
    it(`accepts every known id for ${direction}`, () => {
      for (const id of IDS) assert.equal(parseSwipeAction(id, direction), id);
    });

    it(`falls back to the ${direction} default for unknown values`, () => {
      const fallback = DEFAULT_SWIPE_ACTIONS[direction];
      assert.equal(parseSwipeAction(undefined, direction), fallback);
      assert.equal(parseSwipeAction("bogus", direction), fallback);
      assert.equal(parseSwipeAction(3, direction), fallback);
    });
  }
});

describe("swipeActionFor", () => {
  const plain = { isMarker: false, hasEpisode: false, hasAnilistId: true };

  it("never applies none", () => {
    assert.equal(swipeActionFor("none", { ...plain, hasEpisode: true }), "none");
  });

  it("applies playNext, toggleSelect and remove to every row", () => {
    for (const id of ["playNext", "toggleSelect", "remove"] as const) {
      assert.equal(swipeActionFor(id, plain), id);
      assert.equal(swipeActionFor(id, { ...plain, isMarker: true }), id);
    }
  });

  it("applies playNow only to non-marker rows", () => {
    assert.equal(swipeActionFor("playNow", plain), "playNow");
    assert.equal(swipeActionFor("playNow", { ...plain, isMarker: true }), "none");
  });

  it("applies openAnilist only to non-marker rows with an AniList id", () => {
    assert.equal(swipeActionFor("openAnilist", plain), "openAnilist");
    assert.equal(swipeActionFor("openAnilist", { ...plain, hasAnilistId: false }), "none");
    assert.equal(swipeActionFor("openAnilist", { ...plain, isMarker: true }), "none");
  });

  it("applies addNextEpisode only to non-marker rows with an episode", () => {
    assert.equal(
      swipeActionFor("addNextEpisode", { ...plain, hasEpisode: true }),
      "addNextEpisode",
    );
    assert.equal(swipeActionFor("addNextEpisode", plain), "none");
    assert.equal(
      swipeActionFor("addNextEpisode", { ...plain, isMarker: true, hasEpisode: true }),
      "none",
    );
  });
});

describe("swipeActsOnSelection", () => {
  it("is true only for playNext and remove", () => {
    assert.deepEqual(
      IDS.filter((id) => swipeActsOnSelection(id)),
      ["playNext", "remove"],
    );
  });
});

describe("rowMenuStartsWithPlayback", () => {
  it("is false while either direction plays next", () => {
    assert.equal(rowMenuStartsWithPlayback({ left: "remove", right: "playNext" }), false);
    assert.equal(rowMenuStartsWithPlayback({ left: "playNext", right: "none" }), false);
    assert.equal(rowMenuStartsWithPlayback({ left: "remove", right: "playNow" }), true);
  });
});

describe("swipeRevealLabel", () => {
  const row = { selected: false, queue: false };

  it("switches playNext between Next and Queue", () => {
    assert.equal(swipeRevealLabel("playNext", row), "Next");
    assert.equal(swipeRevealLabel("playNext", { ...row, queue: true }), "Queue");
  });

  it("switches toggleSelect between Select and Unpick", () => {
    assert.equal(swipeRevealLabel("toggleSelect", row), "Select");
    assert.equal(swipeRevealLabel("toggleSelect", { ...row, selected: true }), "Unpick");
  });

  it("labels the other actions", () => {
    assert.equal(swipeRevealLabel("remove", row), "Remove");
    assert.equal(swipeRevealLabel("playNow", row), "Play");
    assert.equal(swipeRevealLabel("openAnilist", row), "AniList");
    assert.equal(swipeRevealLabel("addNextEpisode", row), "Next ep");
    assert.equal(swipeRevealLabel("none", row), "");
  });
});

describe("swipeActionHelp", () => {
  it("describes every action", () => {
    for (const id of IDS) assert.notEqual(swipeActionHelp(id), "");
  });

  it("explains when playNext queues, and a plain none", () => {
    assert.equal(
      swipeActionHelp("playNext"),
      "Plays the row next, or queues it above the separator line when it is below it. Rows of a sub-playlist are always queued. On a selected row, does this for the whole selection.",
    );
    assert.equal(swipeActionHelp("none"), "Does nothing.");
  });
});

describe("clampSwipeOffset", () => {
  const both = { left: "remove", right: "playNext" } as const;

  it("limits the drag to +-140 by default", () => {
    assert.equal(clampSwipeOffset(500, both), 140);
    assert.equal(clampSwipeOffset(-500, both), -140);
    assert.equal(clampSwipeOffset(30, both), 30);
    assert.equal(clampSwipeOffset(-30, both), -30);
  });

  it("honors a custom max", () => {
    assert.equal(clampSwipeOffset(100, both, 50), 50);
  });

  it("zeroes a disabled side and keeps the enabled one", () => {
    const noLeft = { left: "none", right: "toggleSelect" } as const;
    assert.equal(clampSwipeOffset(-80, noLeft), 0);
    assert.equal(clampSwipeOffset(80, noLeft), 80);
    const noRight = { left: "playNext", right: "none" } as const;
    assert.equal(clampSwipeOffset(80, noRight), 0);
    assert.equal(clampSwipeOffset(-80, noRight), -80);
  });
});
