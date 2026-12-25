import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  anilistEpisodeTone,
  anilistEpisodeTooltip,
  anilistTitleTooltip,
  ANILIST_EPISODE_TONE_MEANING,
  ANILIST_TITLE_TONE_MEANING,
  anilistTitleTone,
  episodeNumberFromLabel,
  episodeOrderWarningIds,
  episodePositionsByMedia,
  rowEpisodeTone,
  type EpisodePosition,
} from "./anilist-tones.ts";
import type { MediaItem } from "./types.ts";

function item(id: string, title: string, episodeLabel?: string): MediaItem {
  return { id, title, episodeLabel, artist: "", duration: 0, source: `${id}.mkv`, kind: "video" };
}

describe("episodeNumberFromLabel", () => {
  it("parses EP, E and bare numbers", () => {
    assert.equal(episodeNumberFromLabel("EP08"), 8);
    assert.equal(episodeNumberFromLabel("E21"), 21);
    assert.equal(episodeNumberFromLabel("03"), 3);
  });

  it("rejects missing labels and episode zero", () => {
    assert.equal(episodeNumberFromLabel(undefined), null);
    assert.equal(episodeNumberFromLabel("EP00"), null);
    assert.equal(episodeNumberFromLabel("Special"), null);
  });
});

describe("episodeOrderWarningIds", () => {
  it("flags the episodes that take part in an inversion", () => {
    const eps = [2, 3, 6, 5, 9, 8, 12];
    const items = eps.map((ep) => item(`e${ep}`, "Show", `EP${ep}`));
    assert.deepEqual([...episodeOrderWarningIds(items)].sort(), ["e5", "e6", "e8", "e9"]);
  });

  it("ignores other shows in between", () => {
    const items = [item("a1", "A", "EP1"), item("b9", "B", "EP9"), item("a2", "A", "EP2")];
    assert.equal(episodeOrderWarningIds(items).size, 0);
  });
});

describe("anilistTitleTone", () => {
  it("waits for a match and the list status", () => {
    assert.equal(anilistTitleTone(false, null, false), null);
    assert.equal(anilistTitleTone(undefined, null, true), null);
  });

  it("colors by list status", () => {
    assert.equal(anilistTitleTone(false, null, true), "orange");
    assert.equal(anilistTitleTone(true, "DROPPED", true), "red");
    assert.equal(anilistTitleTone(true, "COMPLETED", true), "yellow");
    assert.equal(anilistTitleTone(true, "PAUSED", true), "blue");
    assert.equal(anilistTitleTone(true, "CURRENT", true), null);
  });
});

describe("anilistEpisodeTone", () => {
  const below = { aboveCurrent: false, isCurrent: false };

  it("needs a known progress", () => {
    assert.equal(anilistEpisodeTone(5, null, below), null);
  });

  it("marks the next and the watched episodes", () => {
    assert.equal(anilistEpisodeTone(5, 4, { aboveCurrent: false, isCurrent: true }), "green");
    assert.equal(anilistEpisodeTone(5, 5, { aboveCurrent: false, isCurrent: true }), null);
    assert.equal(anilistEpisodeTone(5, 4, below), "green");
    assert.equal(anilistEpisodeTone(3, 4, below), "blue");
  });

  it("accepts a gap filled between the current row and this one", () => {
    const epPositions = [
      { ep: 5, index: 1 },
      { ep: 6, index: 2 },
      { ep: 7, index: 3 },
    ];
    const opts = { ...below, epPositions, thisIndex: 3, currentIndex: 0 };
    assert.equal(anilistEpisodeTone(7, 4, opts), null);
  });

  it("warns about a gap that is not filled", () => {
    const epPositions = [
      { ep: 5, index: 1 },
      { ep: 7, index: 3 },
    ];
    const opts = { ...below, epPositions, thisIndex: 3, currentIndex: 0 };
    assert.equal(anilistEpisodeTone(7, 4, opts), "yellow");
  });

  it("colors another copy of the current episode like the current row", () => {
    const epPositions = [
      { ep: 5, index: 0 },
      { ep: 5, index: 1 },
      { ep: 5, index: 2 },
    ];
    const at = (thisIndex: number) => ({
      aboveCurrent: thisIndex < 1,
      isCurrent: thisIndex === 1,
      epPositions,
      thisIndex,
      currentIndex: 1,
    });
    for (const thisIndex of [0, 1, 2]) {
      assert.equal(anilistEpisodeTone(5, 4, at(thisIndex)), "green");
      assert.equal(anilistEpisodeTone(5, 5, at(thisIndex)), null);
      assert.equal(anilistEpisodeTone(5, 3, at(thisIndex)), "yellow");
    }
  });

  it("warns about every unwatched episode above the current row", () => {
    const above = {
      aboveCurrent: true,
      isCurrent: false,
      epPositions: [],
      thisIndex: 0,
      currentIndex: 2,
    };
    assert.equal(anilistEpisodeTone(7, 4, above), "red");
    assert.equal(anilistEpisodeTone(5, 4, above), "red");
    assert.equal(anilistEpisodeTone(4, 4, above), null);
  });
});

describe("episodePositionsByMedia", () => {
  it("groups target episodes by show and never pairs a label episode with a show", () => {
    const items = [item("a", "A", "EP79"), item("b", "B", "EP1"), item("c", "A", "EP80")];
    const positions = episodePositionsByMedia(items, {
      "a.mkv": { mediaId: 1, effectiveEpisode: 7 },
      "c.mkv": { mediaId: 1 },
    });
    assert.deepEqual(positions.get(1), [{ ep: 7, index: 0 }]);
    assert.equal(positions.size, 1);
  });
});

describe("rowEpisodeTone", () => {
  const none = new Map<number, EpisodePosition[]>();

  it("has no tone without a list entry or a target episode", () => {
    assert.equal(rowEpisodeTone(undefined, 0, 0, none), null);
    assert.equal(rowEpisodeTone({ effectiveEpisode: 5, progress: 4 }, 0, 0, none), null);
    const notInList = { inList: false, effectiveEpisode: 5, progress: 4 };
    assert.equal(rowEpisodeTone(notInList, 0, 0, none), null);
    assert.equal(rowEpisodeTone({ inList: true, progress: 4 }, 0, 0, none), null);
  });

  it("warns about an unwatched episode above the current row", () => {
    const info = { inList: true, effectiveEpisode: 5, progress: 4, mediaId: 1 };
    assert.equal(rowEpisodeTone(info, 0, 2, none), "red");
  });

  it("marks the next episode below the current row", () => {
    const info = { inList: true, effectiveEpisode: 5, progress: 4, mediaId: 1 };
    assert.equal(rowEpisodeTone(info, 3, 1, none), "green");
  });

  it("warns about a gap that the playlist does not fill", () => {
    const items = [item("a", "A", "EP5"), item("b", "A", "EP7")];
    const infoBySource = {
      "a.mkv": { inList: true, mediaId: 1, effectiveEpisode: 5, progress: 4 },
      "b.mkv": { inList: true, mediaId: 1, effectiveEpisode: 7, progress: 4 },
    };
    const positions = episodePositionsByMedia(items, infoBySource);
    assert.equal(rowEpisodeTone(infoBySource["b.mkv"], 1, 0, positions), "yellow");
  });
});

describe("anilistEpisodeTooltip", () => {
  it("reports a row without info as not looked up", () => {
    assert.equal(anilistEpisodeTooltip(undefined), "AniList: not looked up yet");
  });

  it("reports a deferred lookup before anything else", () => {
    assert.equal(
      anilistEpisodeTooltip({ matched: false, deferred: true, inList: true }),
      "AniList: lookup deferred, retrying",
    );
  });

  it("reports a missing match", () => {
    assert.equal(anilistEpisodeTooltip({ matched: false }), "AniList: no match");
  });

  it("reports list status that is not loaded yet", () => {
    assert.equal(anilistEpisodeTooltip({ matched: true }), "AniList: list status not loaded");
  });

  it("reports a show that is not on the list", () => {
    assert.equal(anilistEpisodeTooltip({ matched: true, inList: false }), "AniList: not on list");
  });

  it("shows progress, episode count and status", () => {
    assert.equal(
      anilistEpisodeTooltip({
        matched: true,
        inList: true,
        progress: 5,
        episodes: 12,
        status: "CURRENT",
      }),
      "AniList: 5/12 (CURRENT)",
    );
  });

  it("falls back for missing progress, episodes and status", () => {
    assert.equal(anilistEpisodeTooltip({ matched: true, inList: true }), "AniList: 0/? (unknown)");
    assert.equal(
      anilistEpisodeTooltip({
        matched: true,
        inList: true,
        progress: null,
        episodes: null,
        status: null,
      }),
      "AniList: 0/? (unknown)",
    );
  });
});

describe("anilistEpisodeTooltip with a tone", () => {
  const info = { matched: true, inList: true, progress: 5, episodes: 12, status: "CURRENT" };

  it("appends the meaning of each episode tone on its own line", () => {
    for (const tone of ["red", "yellow", "green", "blue"] as const) {
      assert.equal(
        anilistEpisodeTooltip(info, tone),
        `AniList: 5/12 (CURRENT)\n${ANILIST_EPISODE_TONE_MEANING[tone]}`,
      );
    }
  });

  it("adds nothing without a tone or for a title-only tone", () => {
    assert.equal(anilistEpisodeTooltip(info, null), "AniList: 5/12 (CURRENT)");
    assert.equal(anilistEpisodeTooltip(info, "orange"), "AniList: 5/12 (CURRENT)");
    assert.equal(anilistEpisodeTooltip(info), "AniList: 5/12 (CURRENT)");
  });
});

describe("anilistTitleTooltip", () => {
  it("stays empty until there is a match and a list status", () => {
    assert.equal(anilistTitleTooltip(undefined), undefined);
    assert.equal(anilistTitleTooltip({ matched: false, inList: true }), undefined);
    assert.equal(anilistTitleTooltip({ matched: true }), undefined);
  });

  it("reports a show that is not on the list", () => {
    assert.equal(
      anilistTitleTooltip({ matched: true, inList: false }),
      "AniList: not on your list",
    );
  });

  it("names the list status", () => {
    const text = (status: string | null) =>
      anilistTitleTooltip({ matched: true, inList: true, status });
    assert.equal(text("CURRENT"), "AniList: watching");
    assert.equal(text("REPEATING"), "AniList: rewatching");
    assert.equal(text("COMPLETED"), "AniList: completed");
    assert.equal(text("DROPPED"), "AniList: dropped");
    assert.equal(text("PAUSED"), "AniList: paused");
    assert.equal(text("PLANNING"), "AniList: planning");
    assert.equal(text("SOMETHING"), "AniList: something");
    assert.equal(text(null), "AniList: unknown");
  });
});

describe("title tone meanings", () => {
  it("covers every title tone", () => {
    assert.deepEqual(Object.keys(ANILIST_TITLE_TONE_MEANING).sort(), [
      "blue",
      "orange",
      "red",
      "yellow",
    ]);
  });
});
