import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { rowDetails, rowTextLayout, rowTitleState, urlHost } from "./playlist-row-style.ts";

describe("rowTitleState", () => {
  it("is null without any flag", () => {
    assert.equal(rowTitleState({ missing: false, network: false, played: false }), null);
  });

  it("reports each flag on its own", () => {
    assert.equal(rowTitleState({ missing: true, network: false, played: false }), "missing");
    assert.equal(rowTitleState({ missing: false, network: true, played: false }), "network");
    assert.equal(rowTitleState({ missing: false, network: false, played: true }), "played");
  });

  it("prefers missing over network and played", () => {
    assert.equal(rowTitleState({ missing: true, network: true, played: true }), "missing");
    assert.equal(rowTitleState({ missing: true, network: false, played: true }), "missing");
    assert.equal(rowTitleState({ missing: true, network: true, played: false }), "missing");
  });

  it("prefers network over played", () => {
    assert.equal(rowTitleState({ missing: false, network: true, played: true }), "network");
  });
});

describe("rowDetails", () => {
  const source = "https://www.example.com/watch";

  it("is the channel of a video link", () => {
    const item = { source, artist: "", videoLink: true, subtitle: "example.com · Some Channel" };
    assert.equal(rowDetails({ ...item, channel: "Some Channel" }), "Some Channel");
    assert.equal(rowDetails(item), "");
  });

  it("is the subtitle, else the artist", () => {
    assert.equal(rowDetails({ source: "a.mkv", artist: "B", subtitle: "Pilot" }), "Pilot");
    assert.equal(rowDetails({ source: "a.mkv", artist: "B" }), "B");
  });

  it("leaves out a subtitle that repeats the host", () => {
    assert.equal(rowDetails({ source, artist: "", subtitle: "example.com" }), "");
  });
});

describe("rowTextLayout", () => {
  const row = { available: 200, title: 100, episode: 30, badges: 0, gap: 6 };

  it("keeps everything on one line when it fits exactly", () => {
    assert.equal(rowTextLayout({ ...row, badges: 58 }), "inline");
    assert.equal(rowTextLayout({ ...row, title: 164 }), "inline");
  });

  it("moves only the badges when title and episode fit without them", () => {
    assert.equal(rowTextLayout({ ...row, badges: 59 }), "badges-below");
  });

  it("wraps a title that does not fit next to its episode, with or without badges", () => {
    assert.equal(rowTextLayout({ ...row, title: 165 }), "wrapped");
    assert.equal(rowTextLayout({ ...row, title: 165, badges: 40 }), "wrapped");
  });

  it("leaves no gap for a missing episode", () => {
    assert.equal(rowTextLayout({ ...row, title: 200, episode: 0 }), "inline");
  });
});

describe("urlHost", () => {
  it("is the host of a URL without a leading www.", () => {
    assert.equal(urlHost("https://www.youtube.com/watch?v=abc"), "youtube.com");
    assert.equal(urlHost("http://m.example.com/a/show.mkv"), "m.example.com");
  });

  it("shows neither credentials nor a port", () => {
    assert.equal(urlHost("https://user:secret@example.com:8443/show.mkv"), "example.com");
  });

  it("is null for anything but an http or https URL", () => {
    assert.equal(urlHost("/x/Berserk 01.mkv"), null);
    assert.equal(urlHost("sftp://user@example.com/show.mkv"), null);
  });

  it("is null for an invalid URL", () => {
    assert.equal(urlHost("https://[Kumo] x.mkv"), null);
  });
});
