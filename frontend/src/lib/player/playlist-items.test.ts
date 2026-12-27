import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { pathToMediaItem, playlistFromPayload, rowsForPaths } from "./playlist-items.ts";

const PATH = "/x/1997 - Serien - 55 - Berserk 01.mkv";
const YOUTUBE = "https://www.youtube.com/watch?v=abc";
const VIDEO = {
  title: "A Video",
  episode: null,
  episodeTitle: null,
  year: null,
  kind: null,
  videoLink: true,
  titleResolved: true,
  channel: "Cat",
};

describe("pathToMediaItem", () => {
  it("shows the bare file name without reading an episode or year from it", () => {
    const item = pathToMediaItem(PATH);
    assert.equal(item.title, "1997 - Serien - 55 - Berserk 01.mkv");
    assert.equal(item.episodeLabel, undefined);
    assert.equal(item.year, undefined);
    assert.equal(item.subtitle, undefined);
  });

  it("shows the host of a link to a video site", () => {
    const item = pathToMediaItem("https://www.youtube.com/watch?v=abc");
    assert.equal(item.title, "youtube.com");
    assert.equal(item.subtitle, "youtube.com");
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

  it("keeps the title and channel of a video link", () => {
    const [previous] = playlistFromPayload([YOUTUBE], { [YOUTUBE]: VIDEO }, []);
    const [row] = rowsForPaths([YOUTUBE], [previous!]);
    assert.equal(row?.title, "A Video");
    assert.equal(row?.subtitle, "youtube.com · Cat");
    assert.equal(row?.videoLink, true);
    assert.equal(row?.titleResolved, true);
    assert.equal(row?.channel, "Cat");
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

  it("shows the host and channel of a video link below its title", () => {
    const [row] = playlistFromPayload([YOUTUBE], { [YOUTUBE]: VIDEO }, []);
    assert.equal(row?.title, "A Video");
    assert.equal(row?.subtitle, "youtube.com · Cat");
    assert.equal(row?.artist, "youtube.com · Cat");
    assert.equal(row?.videoLink, true);
    assert.equal(row?.titleResolved, true);
    assert.equal(row?.channel, "Cat");
  });

  it("shows the episode of a matched video link and keeps its host and channel", () => {
    const matched = { ...VIDEO, title: "Berserk", episode: 1 };
    const [row] = playlistFromPayload([YOUTUBE], { [YOUTUBE]: matched }, []);
    assert.equal(row?.title, "Berserk");
    assert.equal(row?.episodeLabel, "EP01");
    assert.equal(row?.subtitle, "youtube.com · Cat");
  });

  it("shows only the host of a video link without a channel", () => {
    const placeholder = { ...VIDEO, title: "YouTube video", titleResolved: false, channel: null };
    const [row] = playlistFromPayload([YOUTUBE], { [YOUTUBE]: placeholder }, []);
    assert.equal(row?.title, "YouTube video");
    assert.equal(row?.subtitle, "youtube.com");
    assert.equal(row?.artist, "youtube.com");
    assert.equal(row?.videoLink, true);
    assert.equal(row?.titleResolved, false);
    assert.equal(row?.channel, undefined);
  });

  it("replaces the placeholder of a video link once its title is known", () => {
    const placeholder = { ...VIDEO, title: "YouTube video", titleResolved: false, channel: null };
    const before = playlistFromPayload([YOUTUBE], { [YOUTUBE]: placeholder }, []);
    const [row] = playlistFromPayload([YOUTUBE], { [YOUTUBE]: VIDEO }, before);
    assert.equal(row?.title, "A Video");
    assert.equal(row?.titleResolved, true);
    assert.equal(row?.channel, "Cat");
  });

  it("notices when only titleResolved of a video link changes", () => {
    const before = playlistFromPayload(
      [YOUTUBE],
      { [YOUTUBE]: { ...VIDEO, titleResolved: false } },
      [],
    );
    const [row] = playlistFromPayload([YOUTUBE], { [YOUTUBE]: VIDEO }, before);
    assert.equal(row?.titleResolved, true);
  });

  it("clears the link fields when the entry is no longer a video link", () => {
    const before = playlistFromPayload([YOUTUBE], { [YOUTUBE]: VIDEO }, []);
    const [row] = playlistFromPayload([YOUTUBE], { [YOUTUBE]: null }, before);
    assert.equal(row?.title, "youtube.com");
    assert.equal(row?.subtitle, "youtube.com");
    assert.equal(row?.videoLink, undefined);
    assert.equal(row?.titleResolved, undefined);
    assert.equal(row?.channel, undefined);
  });

  it("returns the previous rows when the display of a video link is unchanged", () => {
    const prev = playlistFromPayload([YOUTUBE], { [YOUTUBE]: VIDEO }, []);
    assert.equal(playlistFromPayload([YOUTUBE], { [YOUTUBE]: { ...VIDEO } }, prev), prev);
  });

  it("takes over the file name of a direct link, also when nothing else changes", () => {
    const link = "https://files.example.org/download/8f3a";
    const fields = { title: null, episode: null, episodeTitle: null, year: null, kind: null };
    const before = playlistFromPayload([link], { [link]: { ...fields, fileName: "8f3a" } }, []);
    const named = { [link]: { ...fields, fileName: "[Kumo] Frieren - 05.mkv" } };
    const [row] = playlistFromPayload([link], named, before);
    assert.equal(row?.title, before[0]?.title);
    assert.equal(row?.fileName, "[Kumo] Frieren - 05.mkv");
    assert.equal(rowsForPaths([link], [row!])[0]?.fileName, "[Kumo] Frieren - 05.mkv");
  });

  it("returns the previous rows when the payload changes nothing", () => {
    const displays = { [PATH]: BERSERK };
    const prev = playlistFromPayload([PATH, YOUTUBE], displays, []);
    assert.equal(playlistFromPayload([PATH, YOUTUBE], displays, prev), prev);
  });
});
