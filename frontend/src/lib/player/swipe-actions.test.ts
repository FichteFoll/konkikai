import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  clampSwipeOffset,
  DEFAULT_SWIPE_ACTIONS,
  parseSwipeAction,
  SWIPE_ACTION_OPTIONS,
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
    assert.deepEqual(DEFAULT_SWIPE_ACTIONS, { left: "playNext", right: "toggleSelect" });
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
  const plain = { isMarker: false, hasAnilistUser: false };

  it("never applies none", () => {
    assert.equal(swipeActionFor("none", { isMarker: false, hasAnilistUser: true }), "none");
  });

  it("applies playNext, toggleSelect and remove to every row", () => {
    for (const id of ["playNext", "toggleSelect", "remove"] as const) {
      assert.equal(swipeActionFor(id, plain), id);
      assert.equal(swipeActionFor(id, { isMarker: true, hasAnilistUser: false }), id);
    }
  });

  it("applies playNow and openAnilist only to non-marker rows", () => {
    for (const id of ["playNow", "openAnilist"] as const) {
      assert.equal(swipeActionFor(id, plain), id);
      assert.equal(swipeActionFor(id, { isMarker: true, hasAnilistUser: true }), "none");
    }
  });

  it("applies addNextEpisode only to non-marker rows with an AniList user", () => {
    assert.equal(
      swipeActionFor("addNextEpisode", { isMarker: false, hasAnilistUser: true }),
      "addNextEpisode",
    );
    assert.equal(swipeActionFor("addNextEpisode", plain), "none");
    assert.equal(
      swipeActionFor("addNextEpisode", { isMarker: true, hasAnilistUser: true }),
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

  it("keeps today's playNext text and a plain none", () => {
    assert.equal(
      swipeActionHelp("playNext"),
      "Plays the row next, or queues it above the separator line when it is below it. On a selected row, does this for the whole selection.",
    );
    assert.equal(swipeActionHelp("none"), "Does nothing.");
  });
});

describe("clampSwipeOffset", () => {
  const both = { left: "playNext", right: "toggleSelect" } as const;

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
