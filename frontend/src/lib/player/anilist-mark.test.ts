import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  anilistNextEpisode,
  anilistNextRedundant,
  MARK_WATCHED_CHOICE_LABEL,
  markWatchedErrorMessage,
  markWatchedQuestion,
  markWatchedTarget,
  scoreTarget,
} from "./anilist-mark.ts";

describe("scoreTarget", () => {
  it("offers the show of a matched row on the list", () => {
    assert.equal(scoreTarget({ matched: true, mediaId: 42, inList: true }), 42);
  });

  it("offers nothing for an unmatched row or a show not on the list", () => {
    assert.equal(scoreTarget(undefined), null);
    assert.equal(scoreTarget({ matched: false, mediaId: 42, inList: true }), null);
    assert.equal(scoreTarget({ matched: true, inList: true }), null);
    assert.equal(scoreTarget({ matched: true, mediaId: 42, inList: false }), null);
    assert.equal(scoreTarget({ matched: true, mediaId: 42 }), null);
  });
});

describe("markWatchedTarget", () => {
  it("offers nothing for an unmatched row", () => {
    assert.equal(markWatchedTarget(undefined), null);
    assert.equal(markWatchedTarget({ matched: false, mediaId: 42, effectiveEpisode: 3 }), null);
    assert.equal(markWatchedTarget({ matched: true, effectiveEpisode: 3 }), null);
  });

  it("offers nothing when the list progress is already at the episode", () => {
    assert.equal(
      markWatchedTarget({
        matched: true,
        mediaId: 42,
        inList: true,
        progress: 3,
        effectiveEpisode: 3,
      }),
      null,
    );
  });

  it("offers the target episode below the list progress", () => {
    assert.equal(
      markWatchedTarget({
        matched: true,
        mediaId: 42,
        inList: true,
        progress: 7,
        effectiveEpisode: 3,
      }),
      3,
    );
  });

  it("offers nothing without a target episode", () => {
    assert.equal(markWatchedTarget({ matched: true, mediaId: 42, inList: false }), null);
  });
});

describe("markWatchedQuestion", () => {
  it("names the list progress", () => {
    assert.equal(markWatchedQuestion(12), "AniList progress is at episode 12.");
  });

  it("names the completed status of a show completed without progress", () => {
    assert.equal(markWatchedQuestion(0), "AniList lists this show as completed.");
  });
});

describe("markWatchedErrorMessage", () => {
  it("explains an unavailable AniList", () => {
    assert.equal(
      markWatchedErrorMessage({ error: "list_unavailable" }, 3),
      "AniList is unavailable, try again later",
    );
  });

  it("names the episode count an episode is past", () => {
    assert.equal(
      markWatchedErrorMessage({ error: "episode_beyond_total", total: 12 }, 13),
      "Episode 13 is past the show's 12 episodes",
    );
  });

  it("explains a source without an AniList match or episode", () => {
    assert.equal(
      markWatchedErrorMessage({ error: "no_anilist_match" }, 3),
      "No AniList match for this file",
    );
    assert.equal(
      markWatchedErrorMessage({ error: "no_episode" }, 3),
      "No episode number in this file name",
    );
  });

  it("tells a rate limit apart from an otherwise unavailable match", () => {
    assert.equal(
      markWatchedErrorMessage({ error: "match_unavailable", rateLimited: true }, 3),
      "AniList rate limit reached, try again later",
    );
    assert.equal(
      markWatchedErrorMessage({ error: "match_unavailable", rateLimited: false }, 3),
      "AniList is unavailable, try again later",
    );
  });

  it("falls back to a generic message", () => {
    assert.equal(
      markWatchedErrorMessage({ error: "bad_episode" }, 3),
      "Could not mark episode 3 watched (bad_episode)",
    );
  });
});

describe("MARK_WATCHED_CHOICE_LABEL", () => {
  it("labels every choice", () => {
    assert.deepEqual(MARK_WATCHED_CHOICE_LABEL, {
      keep_dates: "Keep start date",
      restart: "Start over",
      rewatch: "Rewatch",
    });
  });
});

describe("anilistNextRedundant", () => {
  it("holds when the list progress is at the row's target episode", () => {
    assert.equal(
      anilistNextRedundant({
        matched: true,
        mediaId: 99,
        inList: true,
        progress: 2,
        effectiveEpisode: 2,
      }),
      true,
    );
  });

  it("holds when the row's target episode is the next one", () => {
    assert.equal(
      anilistNextRedundant({
        matched: true,
        mediaId: 99,
        inList: true,
        progress: 2,
        effectiveEpisode: 3,
      }),
      true,
    );
  });

  it("does not hold when the list progress is elsewhere", () => {
    assert.equal(
      anilistNextRedundant({
        matched: true,
        mediaId: 42,
        inList: true,
        progress: 1,
        effectiveEpisode: 3,
      }),
      false,
    );
  });

  it("treats a show off the list as progress 0", () => {
    assert.equal(
      anilistNextRedundant({ matched: true, mediaId: 42, inList: false, effectiveEpisode: 0 }),
      true,
    );
    assert.equal(
      anilistNextRedundant({ matched: true, mediaId: 42, inList: false, effectiveEpisode: 1 }),
      true,
    );
    assert.equal(
      anilistNextRedundant({ matched: true, mediaId: 42, inList: false, effectiveEpisode: 2 }),
      false,
    );
  });

  it("does not hold for an unmatched row, an unknown list status or no target episode", () => {
    assert.equal(anilistNextRedundant(undefined), false);
    assert.equal(anilistNextRedundant({ matched: true, mediaId: 42, effectiveEpisode: 0 }), false);
    assert.equal(
      anilistNextRedundant({ matched: false, inList: true, progress: 3, effectiveEpisode: 3 }),
      false,
    );
    assert.equal(
      anilistNextRedundant({ matched: true, mediaId: 42, inList: true, progress: 3 }),
      false,
    );
  });
});

describe("anilistNextEpisode", () => {
  it("is the episode after the list progress", () => {
    assert.equal(anilistNextEpisode({ matched: true, mediaId: 42, inList: true, progress: 3 }), 4);
  });

  it("is episode 1 for a show off the list", () => {
    assert.equal(anilistNextEpisode({ matched: true, mediaId: 42, inList: false }), 1);
  });

  it("is null for a finished show or an unknown list status", () => {
    assert.equal(
      anilistNextEpisode({ matched: true, mediaId: 42, inList: true, progress: 12, episodes: 12 }),
      null,
    );
    assert.equal(anilistNextEpisode({ matched: true, mediaId: 42 }), null);
    assert.equal(anilistNextEpisode(undefined), null);
  });
});
