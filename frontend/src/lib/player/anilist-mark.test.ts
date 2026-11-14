import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  anilistNextEpisode,
  anilistNextFollowsRow,
  MARK_WATCHED_CHOICE_LABEL,
  markWatchedErrorMessage,
  markWatchedQuestion,
  markWatchedTarget,
} from "./anilist-mark.ts";

describe("markWatchedTarget", () => {
  it("targets a matched show that is not on the list", () => {
    assert.deepEqual(markWatchedTarget({ matched: true, mediaId: 42, inList: false }, "EP03"), {
      mediaId: 42,
      episode: 3,
    });
  });

  it("offers nothing when the list progress is already at the episode", () => {
    assert.equal(
      markWatchedTarget({ matched: true, mediaId: 42, inList: true, progress: 3 }, "EP03"),
      null,
    );
  });

  it("targets an episode below the list progress", () => {
    assert.deepEqual(
      markWatchedTarget({ matched: true, mediaId: 42, inList: true, progress: 7 }, "EP03"),
      { mediaId: 42, episode: 3 },
    );
  });

  it("uses the episode and media after an anime-relations redirect", () => {
    assert.deepEqual(
      markWatchedTarget(
        { matched: true, mediaId: 99, inList: true, progress: 1, effectiveEpisode: 2 },
        "EP14",
      ),
      { mediaId: 99, episode: 2 },
    );
  });

  it("offers nothing for an unmatched row or one without a known episode", () => {
    assert.equal(markWatchedTarget(undefined, "EP03"), null);
    assert.equal(markWatchedTarget({ matched: false, mediaId: 42 }, "EP03"), null);
    assert.equal(markWatchedTarget({ matched: true }, "EP03"), null);
    assert.equal(markWatchedTarget({ matched: true, mediaId: 42 }, undefined), null);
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

describe("anilistNextFollowsRow", () => {
  it("holds when the list progress is at the row's episode", () => {
    assert.equal(
      anilistNextFollowsRow({ matched: true, mediaId: 42, inList: true, progress: 3 }, "EP03"),
      true,
    );
  });

  it("does not hold when the list progress is elsewhere", () => {
    assert.equal(
      anilistNextFollowsRow({ matched: true, mediaId: 42, inList: true, progress: 1 }, "EP03"),
      false,
    );
  });

  it("treats a show off the list as progress 0", () => {
    assert.equal(
      anilistNextFollowsRow(
        { matched: true, mediaId: 42, inList: false, effectiveEpisode: 0 },
        null,
      ),
      true,
    );
    assert.equal(
      anilistNextFollowsRow({ matched: true, mediaId: 42, inList: false }, "EP01"),
      false,
    );
  });

  it("uses the episode after an anime-relations redirect", () => {
    assert.equal(
      anilistNextFollowsRow(
        { matched: true, mediaId: 99, inList: true, progress: 2, effectiveEpisode: 2 },
        "EP14",
      ),
      true,
    );
  });

  it("does not hold for an unmatched row, an unknown list status or no episode", () => {
    assert.equal(anilistNextFollowsRow(undefined, "EP03"), false);
    assert.equal(anilistNextFollowsRow({ matched: true, mediaId: 42 }, "EP00"), false);
    assert.equal(
      anilistNextFollowsRow({ matched: false, inList: true, progress: 3 }, "EP03"),
      false,
    );
    assert.equal(
      anilistNextFollowsRow({ matched: true, mediaId: 42, inList: true, progress: 3 }, null),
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
