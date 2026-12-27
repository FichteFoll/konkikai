import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  matchesPlaylistFilter,
  playlistFilterCounts,
  playlistView,
  rangeIds,
  visibleSelection,
} from "./playlist-filter.ts";
import { formatPlaylistMarker } from "./playlist-markers.ts";
import type { MediaItem } from "./types.ts";

const SEP = "-".repeat(50);
const START_A = `${"-".repeat(25)}[a]${"-".repeat(25)}`;
const END_A = `${"-".repeat(25)}[/a]${"-".repeat(26)}`;
const START_B = formatPlaylistMarker("b", [START_A, END_A]);

function item(source: string, extra: Partial<MediaItem> = {}): MediaItem {
  return {
    id: source,
    title: source,
    artist: "",
    duration: 0,
    source,
    kind: "video",
    ...extra,
  };
}

const items = (...sources: string[]) => sources.map((s) => item(s));
const NONE = new Set<string>();

describe("matchesPlaylistFilter", () => {
  it("matches the title case-insensitively", () => {
    const it1 = item("/x/a.mkv", { title: "Frieren" });
    assert.equal(matchesPlaylistFilter(it1, "frier"), true);
    assert.equal(matchesPlaylistFilter(it1, "FRIEREN"), true);
    assert.equal(matchesPlaylistFilter(it1, "dungeon"), false);
  });

  it("matches the episode label", () => {
    const it1 = item("/x/a.mkv", { title: "Frieren", episodeLabel: "EP08" });
    assert.equal(matchesPlaylistFilter(it1, "ep08"), true);
    assert.equal(matchesPlaylistFilter(it1, "EP09"), false);
  });

  it("matches the basename of the path but not its directories", () => {
    const it1 = item("/shows/Frieren/ep01.mkv", { title: "Something else" });
    assert.equal(matchesPlaylistFilter(it1, "ep01"), true);
    assert.equal(matchesPlaylistFilter(it1, "Frieren"), false);
    assert.equal(matchesPlaylistFilter(it1, "shows"), false);
  });

  it("matches the file name the backend read instead of the end of the URL", () => {
    const it1 = item("https://files.example.org/download/8f3a", {
      title: "Frieren",
      fileName: "[Kumo] Frieren - 05 (1080p).mkv",
    });
    assert.equal(matchesPlaylistFilter(it1, "kumo"), true);
    assert.equal(matchesPlaylistFilter(it1, "1080P"), true);
    assert.equal(matchesPlaylistFilter(it1, "8f3a"), false);
  });

  it("matches everything for an empty or whitespace-only query", () => {
    const it1 = item("/x/a.mkv");
    assert.equal(matchesPlaylistFilter(it1, ""), true);
    assert.equal(matchesPlaylistFilter(it1, "   "), true);
  });

  it("matches every AniList name, whichever language the row shows", () => {
    const it1 = item("/x/[Grp] Sousou no Frieren - 01.mkv", { title: "Sousou no Frieren" });
    const names = {
      english: "Frieren: Beyond Journey's End",
      native: "葬送のフリーレン",
    };
    assert.equal(matchesPlaylistFilter(it1, "beyond", names), true);
    assert.equal(matchesPlaylistFilter(it1, "葬送", names), true);
    assert.equal(matchesPlaylistFilter(it1, "sousou", names), true);
    assert.equal(matchesPlaylistFilter(it1, "beyond"), false);
  });

  it("trims the query", () => {
    assert.equal(matchesPlaylistFilter(item("/x/a.mkv"), "  a.mkv "), true);
  });
});

describe("playlistView", () => {
  const opts = { query: "", collapsed: NONE, currentId: null };

  it("hides nothing and counts all members for an empty query", () => {
    const list = items("/x/1.mkv", START_A, "/x/2.mkv", "/x/3.mkv", END_A);
    const view = playlistView(list, opts);
    assert.deepEqual(view.hiddenBy, [null, null, null, null, null]);
    assert.deepEqual([...view.sectionSizes], [[1, 2]]);
  });

  it("hides non-matching items but keeps separators and markers", () => {
    const list = items("/x/1.mkv", SEP, START_A, "/x/2.mkv", END_A);
    const view = playlistView(list, { ...opts, query: "nomatch" });
    assert.deepEqual(view.hiddenBy, ["filter", null, null, "filter", null]);
  });

  it("counts matching members only, and 0 for groups without matches", () => {
    const list = items(
      START_A,
      "/x/hit1.mkv",
      "/x/miss.mkv",
      "/x/hit2.mkv",
      END_A,
      START_B,
      "/x/miss2.mkv",
    );
    const view = playlistView(list, { ...opts, query: "hit" });
    assert.equal(view.sectionSizes.get(0), 2);
    assert.equal(view.sectionSizes.get(5), 0);
    assert.equal(view.hiddenBy[5], null);
    assert.equal(view.hiddenBy[6], "filter");
    assert.equal(view.hiddenBy[2], "filter");
    assert.equal(view.hiddenBy[1], null);
  });

  it("keeps a non-matching playing row visible, outside and inside a group", () => {
    const list = items("/x/1.mkv", START_A, "/x/2.mkv", END_A);
    const outside = playlistView(list, { ...opts, query: "zzz", currentId: "/x/1.mkv" });
    assert.equal(outside.hiddenBy[0], null);
    const inside = playlistView(list, { ...opts, query: "zzz", currentId: "/x/2.mkv" });
    assert.equal(inside.hiddenBy[2], null);
    assert.equal(inside.sectionSizes.get(1), 0);
  });

  it("keeps the playing row visible inside a collapsed group", () => {
    const list = items(START_A, "/x/1.mkv", "/x/2.mkv", END_A);
    const view = playlistView(list, {
      query: "",
      collapsed: new Set([START_A]),
      currentId: "/x/2.mkv",
    });
    assert.deepEqual(view.hiddenBy, [null, "collapse", null, "collapse"]);
  });

  it("hides members and the end marker of a collapsed group, also while filtering", () => {
    const list = items(START_A, "/x/hit.mkv", "/x/miss.mkv", END_A, "/x/hit2.mkv");
    const view = playlistView(list, {
      query: "hit",
      collapsed: new Set([START_A]),
      currentId: null,
    });
    assert.deepEqual(view.hiddenBy, [null, "collapse", "collapse", "collapse", null]);
    assert.equal(view.sectionSizes.get(0), 1);
  });

  it("keeps rows whose AniList names match", () => {
    const list = items(START_A, "/x/1.mkv", "/x/2.mkv", END_A);
    const titleNames = { "/x/1.mkv": { names: { english: "Hit" } } };
    const view = playlistView(list, { ...opts, query: "hit", titleNames });
    assert.deepEqual(view.hiddenBy, [null, null, "filter", null]);
    assert.equal(view.sectionSizes.get(0), 1);
  });

  it("does not hide the end marker of an expanded group", () => {
    const list = items(START_A, "/x/1.mkv", END_A);
    assert.deepEqual(playlistView(list, opts).hiddenBy, [null, null, null]);
  });

  it("collapses an implicitly closed group up to the next marker", () => {
    const list = items(START_A, "/x/1.mkv", SEP, "/x/2.mkv");
    const view = playlistView(list, { ...opts, collapsed: new Set([START_A]) });
    assert.deepEqual(view.hiddenBy, [null, "collapse", null, null]);
  });
});

describe("playlistFilterCounts", () => {
  it("counts non-marker rows only", () => {
    const list = items("/x/hit.mkv", SEP, START_A, "/x/miss.mkv", END_A);
    assert.deepEqual(playlistFilterCounts(list, "hit"), { matches: 1, total: 2 });
    assert.deepEqual(playlistFilterCounts(list, ""), { matches: 2, total: 2 });
  });

  it("counts rows matched by their AniList names", () => {
    const list = items("/x/1.mkv", "/x/2.mkv");
    const titleNames = { "/x/2.mkv": { names: { romaji: "Hit" } } };
    assert.deepEqual(playlistFilterCounts(list, "hit", titleNames), { matches: 1, total: 2 });
  });
});

describe("rangeIds", () => {
  const list = items("a", "b", "c", "d", "e");

  it("returns the inclusive range in both directions", () => {
    const hiddenBy = list.map(() => null);
    assert.deepEqual(rangeIds(list, hiddenBy, "b", "d"), ["b", "c", "d"]);
    assert.deepEqual(rangeIds(list, hiddenBy, "d", "b"), ["b", "c", "d"]);
  });

  it("skips filter- and collapse-hidden rows", () => {
    const hiddenBy = [null, "filter", "collapse", null, null] as const;
    assert.deepEqual(rangeIds(list, hiddenBy, "a", "d"), ["a", "d"]);
    assert.deepEqual(rangeIds(list, hiddenBy, "d", "a"), ["a", "d"]);
  });

  it("falls back to the target when an id is missing", () => {
    const hiddenBy = list.map(() => null);
    assert.deepEqual(rangeIds(list, hiddenBy, "zz", "c"), ["c"]);
    assert.deepEqual(rangeIds(list, hiddenBy, "a", "zz"), []);
    assert.deepEqual(rangeIds(list, hiddenBy, "zz", "yy"), []);
  });
});

describe("visibleSelection", () => {
  it("drops hidden rows and ids no longer in the playlist", () => {
    const list = items("a", "b", "c", "d");
    const hiddenBy = [null, "filter", "collapse", null] as const;
    const result = visibleSelection(list, hiddenBy, new Set(["a", "b", "c", "d", "gone"]));
    assert.deepEqual([...result].sort(), ["a", "d"]);
  });
});
