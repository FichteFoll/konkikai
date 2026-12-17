import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { pathToMediaItem, rowsForPaths } from "./playlist-items.ts";

const PATH = "/x/1997 - Serien - 55 - Berserk 01.mkv";

describe("pathToMediaItem", () => {
  it("shows the bare file name without reading an episode or year from it", () => {
    const item = pathToMediaItem(PATH);
    assert.equal(item.title, "1997 - Serien - 55 - Berserk 01.mkv");
    assert.equal(item.episodeLabel, undefined);
    assert.equal(item.year, undefined);
    assert.equal(item.subtitle, undefined);
  });

  it("keeps the placeholder title of a video platform URL", () => {
    const item = pathToMediaItem("https://www.youtube.com/watch?v=abc");
    assert.equal(item.title, "YouTube video");
    assert.equal(item.episodeLabel, undefined);
  });
});

describe("rowsForPaths", () => {
  it("keeps the title, episode label and year the backend set", () => {
    const previous = {
      ...pathToMediaItem(PATH),
      title: "Berserk",
      episodeLabel: "EP01",
      year: "1997",
    };
    const [row] = rowsForPaths([PATH], [previous]);
    assert.equal(row?.title, "Berserk");
    assert.equal(row?.episodeLabel, "EP01");
    assert.equal(row?.year, "1997");
  });
});
