import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { pathToMediaItem, playlistFromPayload, rowsForPaths } from "./playlist-items.ts";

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

describe("playlistFromPayload", () => {
  const BERSERK = {
    title: "Berserk",
    episode: 1,
    episodeTitle: "The Black Swordsman",
    year: 1997,
    kind: null,
  };
  const YOUTUBE = "https://www.youtube.com/watch?v=abc";
  const READ_BEFORE = {
    ...pathToMediaItem(PATH),
    title: "Berserk",
    episodeLabel: "EP01",
    subtitle: "The Black Swordsman",
    artist: "The Black Swordsman",
    year: "1997",
  };

  it("reads a new row from its display fields", () => {
    const [row] = playlistFromPayload([PATH], { [PATH]: BERSERK }, []);
    assert.equal(row?.title, "Berserk");
    assert.equal(row?.episodeLabel, "EP01");
    assert.equal(row?.subtitle, "The Black Swordsman");
    assert.equal(row?.artist, "The Black Swordsman");
    assert.equal(row?.year, "1997");
  });

  it("joins the kind and the episode title on the second line", () => {
    const special = { ...BERSERK, kind: "OVA" };
    const [row] = playlistFromPayload([PATH], { [PATH]: special }, []);
    assert.equal(row?.subtitle, "OVA, The Black Swordsman");
  });

  it("replaces the fields of an unchanged path whose display changed", () => {
    const changed = {
      title: "Berserk 1997",
      episode: 2,
      episodeTitle: null,
      year: null,
      kind: null,
    };
    const [row] = playlistFromPayload([PATH], { [PATH]: changed }, [READ_BEFORE]);
    assert.equal(row?.title, "Berserk 1997");
    assert.equal(row?.episodeLabel, "EP02");
    assert.equal(row?.subtitle, undefined);
    assert.equal(row?.artist, "");
    assert.equal(row?.year, undefined);
  });

  it("puts a row back to its bare file name when the display is null", () => {
    const [row] = playlistFromPayload([PATH], { [PATH]: null }, [READ_BEFORE]);
    assert.equal(row?.title, "1997 - Serien - 55 - Berserk 01.mkv");
    assert.equal(row?.episodeLabel, undefined);
    assert.equal(row?.subtitle, undefined);
    assert.equal(row?.year, undefined);
  });

  it("keeps the previous row of a path without a key", () => {
    const resolved = { ...pathToMediaItem(YOUTUBE), title: "A resolved title" };
    const [row] = playlistFromPayload([YOUTUBE], {}, [resolved]);
    assert.equal(row, resolved);
  });

  it("returns the previous rows when the payload changes nothing", () => {
    const displays = { [PATH]: BERSERK };
    const prev = playlistFromPayload([PATH, YOUTUBE], displays, []);
    assert.equal(playlistFromPayload([PATH, YOUTUBE], displays, prev), prev);
  });
});
