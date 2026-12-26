import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { nowPlayingDetail, nowPlayingHeading } from "./now-playing-lines.ts";
import type { MediaItem } from "./types.ts";

function item(source: string, extra: Partial<MediaItem> = {}): MediaItem {
  return { id: "1", title: "Title", artist: "", duration: 0, source, kind: "video", ...extra };
}

describe("nowPlayingDetail", () => {
  it("shows the full file name of a POSIX path", () => {
    assert.equal(
      nowPlayingDetail(
        item(
          "/media/Kuroneko to Majo no Kyoushitsu E20 [1080p][AAC][JapDub][GerEngSub][Web-DL].mkv",
        ),
      ),
      "Kuroneko to Majo no Kyoushitsu E20 [1080p][AAC][JapDub][GerEngSub][Web-DL].mkv",
    );
  });

  it("shows the file name of a Windows path", () => {
    assert.equal(
      nowPlayingDetail(item("D:\\Anime\\Frieren\\[SubsPlease] Frieren - 05 (1080p).mkv")),
      "[SubsPlease] Frieren - 05 (1080p).mkv",
    );
  });

  it("shows artist and year of a URL", () => {
    assert.equal(
      nowPlayingDetail(
        item("https://www.youtube.com/watch?v=abc", { artist: "youtube.com", year: "2024" }),
      ),
      "youtube.com · 2024",
    );
  });
});

describe("nowPlayingHeading", () => {
  const current = item("/media/[Kumo] Example Show X - 05 (1080p).mkv", {
    title: "Example Show X",
    episodeLabel: "EP05",
    subtitle: "The Lighthouse Letter",
  });

  it("takes title, episode and subtitle from the playlist item behind a live mpv title", () => {
    const live = item(current.source, { title: "Example Show X - 05 - The Lighthouse Letter" });
    assert.deepEqual(nowPlayingHeading(live, current), {
      title: "Example Show X",
      episodeLabel: "EP05",
      subtitle: "The Lighthouse Letter",
    });
  });

  it("keeps the track's own title when the current item is another one", () => {
    const live = item("mpv", { id: "live-mpv", title: "Some stream" });
    assert.deepEqual(nowPlayingHeading(live, current), {
      title: "Some stream",
      episodeLabel: undefined,
      subtitle: undefined,
    });
  });
});
