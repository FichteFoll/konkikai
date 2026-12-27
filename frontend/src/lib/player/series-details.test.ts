import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  airingStatusLabel,
  detailsTitle,
  episodeOfLabel,
  listProgressLabel,
  seasonLabel,
  seriesState,
  untilLabel,
} from "./series-details.ts";

describe("seriesState", () => {
  it("is none without a source", () => {
    assert.equal(seriesState(null, { matched: true }), "none");
  });

  it("is pending without info", () => {
    assert.equal(seriesState("/a/show.mkv", undefined), "pending");
    assert.equal(seriesState("https://example.com/v", undefined), "pending");
  });

  it("is pending while deferred", () => {
    assert.equal(seriesState("/a/show.mkv", { matched: false, deferred: true }), "pending");
  });

  it("is matched for a match, also for a URL", () => {
    assert.equal(seriesState("/a/show.mkv", { matched: true }), "matched");
    assert.equal(seriesState("https://example.com/v", { matched: true }), "matched");
  });

  it("is unmatchable for an unmatched URL", () => {
    assert.equal(seriesState("https://youtu.be/x", { matched: false }), "unmatchable");
  });

  it("is unmatched for an unmatched file", () => {
    assert.equal(seriesState("/a/show.mkv", { matched: false }), "unmatched");
  });

  it("is unmatchable for a video link without a known title, also without info", () => {
    const item = { videoLink: true, titleResolved: false };
    assert.equal(seriesState("https://youtu.be/x", undefined, item), "unmatchable");
    assert.equal(seriesState("https://youtu.be/x", { matched: false }, item), "unmatchable");
  });

  it("is unmatched or matched for a video link with a known title", () => {
    const item = { videoLink: true, titleResolved: true };
    assert.equal(seriesState("https://youtu.be/x", undefined, item), "pending");
    assert.equal(seriesState("https://youtu.be/x", { matched: false }, item), "unmatched");
    assert.equal(seriesState("https://youtu.be/x", { matched: true }, item), "matched");
  });
});

describe("seasonLabel", () => {
  it("joins season and year", () => {
    assert.equal(seasonLabel("FALL", 2024), "Fall 2024");
  });

  it("shows the year alone without a season", () => {
    assert.equal(seasonLabel(null, 2024), "2024");
  });

  it("is null without a year", () => {
    assert.equal(seasonLabel("FALL", null), null);
    assert.equal(seasonLabel(null, null), null);
  });
});

describe("airingStatusLabel", () => {
  it("labels every AniList status", () => {
    assert.equal(airingStatusLabel("FINISHED"), "Finished");
    assert.equal(airingStatusLabel("RELEASING"), "Airing");
    assert.equal(airingStatusLabel("NOT_YET_RELEASED"), "Not yet aired");
    assert.equal(airingStatusLabel("CANCELLED"), "Cancelled");
    assert.equal(airingStatusLabel("HIATUS"), "On hiatus");
  });

  it("is null for an unknown or missing status", () => {
    assert.equal(airingStatusLabel("SOMETHING_NEW"), null);
    assert.equal(airingStatusLabel(null), null);
  });
});

describe("untilLabel", () => {
  it("shows days and hours", () => {
    assert.equal(untilLabel(2 * 86400 + 4 * 3600 + 59), "in 2d 4h");
  });

  it("shows hours and minutes below a day", () => {
    assert.equal(untilLabel(3 * 3600 + 4 * 60 + 30), "in 3h 5m");
  });

  it("shows minutes below an hour", () => {
    assert.equal(untilLabel(12 * 60), "in 12m");
  });

  it("rounds a partial last minute up", () => {
    assert.equal(untilLabel(20), "in 1m");
  });

  it("is now when the time has come", () => {
    assert.equal(untilLabel(0), "now");
    assert.equal(untilLabel(-30), "now");
  });
});

describe("episodeOfLabel", () => {
  it("shows the episode of the total", () => {
    assert.equal(episodeOfLabel(7, 12), "Episode 7 of 12");
  });

  it("shows the episode alone without a total", () => {
    assert.equal(episodeOfLabel(7, null), "Episode 7");
    assert.equal(episodeOfLabel(7, undefined), "Episode 7");
  });

  it("is null without an episode", () => {
    assert.equal(episodeOfLabel(null, 12), null);
    assert.equal(episodeOfLabel(undefined, 12), null);
  });
});

describe("listProgressLabel", () => {
  it("shows progress of the total and the list status", () => {
    assert.equal(listProgressLabel(5, 12, "CURRENT"), "Watched 5 of 12 · Watching");
  });

  it("leaves out an unknown total and a missing status", () => {
    assert.equal(listProgressLabel(5, null, null), "Watched 5");
  });

  it("counts missing progress as none", () => {
    assert.equal(listProgressLabel(null, 12, "PLANNING"), "Watched 0 of 12 · Planning");
  });

  it("shows an unknown status as it is", () => {
    assert.equal(listProgressLabel(1, 2, "NEW_STATUS"), "Watched 1 of 2 · NEW_STATUS");
  });
});

describe("detailsTitle", () => {
  const title = { romaji: "Romaji", english: "English", native: "Native", userPreferred: "Preferred" };

  it("picks the configured language", () => {
    assert.equal(detailsTitle(title, "english"), "English");
    assert.equal(detailsTitle(title, "romaji"), "Romaji");
    assert.equal(detailsTitle(title, "native"), "Native");
  });

  it("uses userPreferred for the parsed language", () => {
    assert.equal(detailsTitle(title, "parsed"), "Preferred");
  });

  it("falls back to userPreferred, then romaji, then an empty string", () => {
    assert.equal(detailsTitle({ ...title, english: null }, "english"), "Preferred");
    assert.equal(detailsTitle({ ...title, english: null, userPreferred: null }, "english"), "Romaji");
    assert.equal(
      detailsTitle({ romaji: null, english: null, native: null, userPreferred: null }, "parsed"),
      "",
    );
  });
});
