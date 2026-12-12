import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { emptyRuntime, getActiveTrack } from "./player-runtime.ts";
import type { MediaItem } from "./types.ts";

function item(artist: string): MediaItem {
  return { id: "a", title: "Show", artist, duration: 1400, source: "/show.mkv", kind: "video" };
}

describe("getActiveTrack", () => {
  const playback = { ...emptyRuntime(), title: "Show" };

  it("has no artist when neither the runtime nor the playlist item has one", () => {
    const track = getActiveTrack({ playlist: [item("")], currentIndex: 0, playback });
    assert.equal(track?.artist, "");
  });

  it("uses the playlist item's artist as the episode title", () => {
    const track = getActiveTrack({
      playlist: [item("Episode title")],
      currentIndex: 0,
      playback,
    });
    assert.equal(track?.artist, "Episode title");
  });
});
