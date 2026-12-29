import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  formatScore,
  normalizeScoreFormat,
  isLoginError,
  parseScoreInput,
  scoreControl,
  scoreErrorMessage,
  stepBelow,
} from "./anilist-score.ts";

describe("stepBelow", () => {
  it("rounds down to a half step", () => {
    assert.equal(stepBelow(7.3), 7);
    assert.equal(stepBelow(7.5), 7.5);
    assert.equal(stepBelow(9.8), 9.5);
  });
});

describe("normalizeScoreFormat", () => {
  it("accepts lower case and dashes", () => {
    assert.equal(normalizeScoreFormat("point-10"), "POINT_10");
    assert.equal(normalizeScoreFormat("POINT_10_DECIMAL"), "POINT_10_DECIMAL");
  });

  it("falls back to POINT_100 for missing or unknown formats", () => {
    assert.equal(normalizeScoreFormat(undefined), "POINT_100");
    assert.equal(normalizeScoreFormat(null), "POINT_100");
    assert.equal(normalizeScoreFormat(""), "POINT_100");
    assert.equal(normalizeScoreFormat("BOGUS"), "POINT_100");
  });
});

describe("scoreControl", () => {
  it("picks the control matching each format", () => {
    assert.deepEqual(scoreControl("POINT_3"), { kind: "smileys", max: 3 });
    assert.deepEqual(scoreControl("POINT_5"), { kind: "stars", max: 5 });
    assert.deepEqual(scoreControl("POINT_10"), { kind: "buttons", max: 10 });
    assert.deepEqual(scoreControl("POINT_10_DECIMAL"), {
      kind: "half-buttons",
      max: 10,
      step: 0.5,
      decimals: 1,
    });
    assert.deepEqual(scoreControl("POINT_100"), {
      kind: "slider",
      max: 100,
      step: 1,
      decimals: 0,
    });
  });
});

describe("parseScoreInput", () => {
  it("accepts the bounds of every format", () => {
    for (const [format, max] of [
      ["POINT_3", 3],
      ["POINT_5", 5],
      ["POINT_10", 10],
      ["POINT_10_DECIMAL", 10],
      ["POINT_100", 100],
    ] as const) {
      assert.deepEqual(parseScoreInput("1", format), { ok: true, value: 1 }, format);
      assert.deepEqual(parseScoreInput(String(max), format), { ok: true, value: max }, format);
      assert.equal(parseScoreInput(String(max + 1), format).ok, false, format);
    }
  });

  it("rejects 0, empty input and text", () => {
    assert.equal(parseScoreInput("0", "POINT_100").ok, false);
    assert.equal(parseScoreInput("", "POINT_100").ok, false);
    assert.equal(parseScoreInput("   ", "POINT_10").ok, false);
    assert.equal(parseScoreInput("great", "POINT_10").ok, false);
    assert.equal(parseScoreInput("-3", "POINT_10").ok, false);
  });

  it("trims and accepts a decimal comma", () => {
    assert.deepEqual(parseScoreInput(" 7,5 ", "POINT_10_DECIMAL"), { ok: true, value: 7.5 });
    assert.deepEqual(parseScoreInput(" 85 ", "POINT_100"), { ok: true, value: 85 });
  });

  it("accepts one decimal off the half-step grid on POINT_10_DECIMAL", () => {
    assert.deepEqual(parseScoreInput("7.3", "POINT_10_DECIMAL"), { ok: true, value: 7.3 });
  });

  it("rejects too precise values", () => {
    assert.deepEqual(parseScoreInput("7.25", "POINT_10_DECIMAL"), {
      ok: false,
      error: "Enter a number from 1 to 10 with at most one decimal",
    });
    assert.deepEqual(parseScoreInput("50.5", "POINT_100"), {
      ok: false,
      error: "Enter a number from 1 to 100",
    });
    assert.equal(parseScoreInput("7.5", "POINT_10").ok, false);
  });
});

describe("formatScore", () => {
  it("writes each format's own notation", () => {
    assert.equal(formatScore(1, "POINT_3"), ":(");
    assert.equal(formatScore(2, "POINT_3"), ":|");
    assert.equal(formatScore(3, "POINT_3"), ":)");
    assert.equal(formatScore(4, "POINT_5"), "4/5");
    assert.equal(formatScore(8, "POINT_10"), "8/10");
    assert.equal(formatScore(7.5, "POINT_10_DECIMAL"), "7.5/10");
    assert.equal(formatScore(85, "POINT_100"), "85/100");
  });
});

describe("scoreErrorMessage", () => {
  it("explains the backend's error codes", () => {
    assert.equal(scoreErrorMessage("bad_score"), "AniList does not accept that score");
    assert.equal(scoreErrorMessage("login_expired"), "Log in to AniList again");
    assert.equal(scoreErrorMessage("not_logged_in"), "Log in to AniList again");
    assert.equal(scoreErrorMessage("update_failed"), "AniList did not save the score, try again");
    assert.equal(scoreErrorMessage("list_unavailable"), "AniList is unavailable, try again");
  });

  it("falls back to a generic message", () => {
    assert.equal(scoreErrorMessage("bad_mediaId"), "Could not save score");
    assert.equal(scoreErrorMessage(undefined), "Could not save score");
  });

  it("tells login errors apart", () => {
    assert.equal(isLoginError("login_expired"), true);
    assert.equal(isLoginError("not_logged_in"), true);
    assert.equal(isLoginError("list_unavailable"), false);
  });
});
