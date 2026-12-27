import { describe, it } from "node:test";
import assert from "node:assert/strict";
import type { MpvEdition, MpvTrack, MpvTracks } from "./api.ts";
import {
  filterChoices,
  qualityChoices,
  trackGroups,
  usesPicker,
  type TrackChoice,
} from "./track-choices.ts";

const choices = (count: number): TrackChoice[] =>
  Array.from({ length: count }, (_, index) => ({ id: index + 1, label: `Track ${index + 1}` }));

describe("usesPicker", () => {
  it("keeps up to 6 choices as buttons and uses the picker from 7 on", () => {
    assert.deepEqual([0, 6, 7].map((count) => usesPicker(choices(count))), [false, false, true]);
  });
});

describe("filterChoices", () => {
  const CHOICES: TrackChoice[] = [
    { id: 1, label: "German", lang: "de" },
    { id: 2, label: "Signs and Songs", lang: "eng" },
    { id: 3, label: "Songs", lang: null },
    { id: 4, label: "1080p60", detail: "399 - 1920x1080 (1080p60) (av1 60 fps 1713 kbps)" },
  ];
  const ids = (query: string) => filterChoices(CHOICES, query).map((choice) => choice.id);

  it("matches the label and keeps the order", () => {
    assert.deepEqual(ids("songs"), [2, 3]);
  });

  it("matches the language code", () => {
    assert.deepEqual(ids("de"), [1]);
  });

  it("matches the detail", () => {
    assert.deepEqual(ids("1920x1080"), [4]);
  });

  it("requires every word, in any order and across the fields", () => {
    assert.deepEqual(ids("songs  eng signs"), [2]);
  });

  it("ignores case in the query and in the choice", () => {
    assert.deepEqual(ids("gERMAN"), [1]);
  });

  it("returns every choice for a blank query", () => {
    assert.deepEqual(ids(""), [1, 2, 3, 4]);
    assert.deepEqual(ids("  "), [1, 2, 3, 4]);
  });

  it("returns nothing without a match", () => {
    assert.deepEqual(ids("french"), []);
  });
});

const editions = (...titles: string[]): MpvEdition[] =>
  titles.map((title, id) => ({ id, title }));

describe("qualityChoices", () => {
  const TITLES: [title: string, label: string, heading: string | undefined][] = [
    [
      "401 - 3840x2160 (2160p60) (av1 60 fps 8844 kbps)",
      "2160p60 · AV1 · 8.8 Mbps",
      "2160p",
    ],
    ["628 - 3840x2160 (vp9 60 fps 27993 kbps)", "2160p60 · VP9 · 28.0 Mbps", "2160p"],
    [
      "399-sr - 1920x1080 (1080p, AI-upscaled) (av1 24 fps 587 kbps)",
      "1080p · AV1 · 587 kbps · AI-upscaled",
      "1080p",
    ],
    ["602 - 256x144 (vp9 12 fps 82 kbps)", "144p · VP9 · 82 kbps", "144p"],
    ["18 - 640x360 (360p) muxed-30 (h264 24 fps) (aac 44100 Hz)", "360p · H.264", "360p"],
    [
      "Bitrate: 1.087 Mbps (h264 [High 4:4:4 Predictive] 640x360 25 fps 1087 kbps) (aac [LC] 1ch 44100 Hz 1087 kbps)",
      "360p · H.264 · 1.1 Mbps",
      "360p",
    ],
    [
      "Bitrate: 327 kbps (h264 [High 4:4:4 Predictive] 320x180 25 fps) (aac [LC] 1ch 44100 Hz)",
      "180p · H.264 · 327 kbps",
      "180p",
    ],
  ];
  for (const [title, label, heading] of TITLES) {
    it(`parses "${title}"`, () => {
      assert.deepEqual(qualityChoices(editions(title)), [{ id: 0, label, heading, detail: title }]);
    });
  }

  const MARKED_TITLES: [title: string, label: string][] = [
    ["337 - 3840x2160 (2160p60 HDR) (vp9 60 fps 28894 kbps)", "2160p60 · VP9 · 28.9 Mbps · HDR"],
    ["616 - 1920x1080 (Premium) (vp9 24 fps 4754 kbps)", "1080p · VP9 · 4.8 Mbps · Premium"],
    ["616 - 1920x1080 (1080p Premium) (vp9 24 fps 4754 kbps)", "1080p · VP9 · 4.8 Mbps · Premium"],
  ];
  for (const [title, label] of MARKED_TITLES) {
    it(`keeps the marker of "${title}"`, () => {
      assert.equal(qualityChoices(editions(title))[0]?.label, label);
    });
  }

  it("takes the name of the resolution from a note with a marker", () => {
    const [choice] = qualityChoices(editions("a - 3840x1600 (2160p60 HDR) (vp9 60 fps 900 kbps)"));
    assert.equal(choice?.heading, "2160p");
  });

  it("leaves out a codec that mpv does not know", () => {
    const [choice] = qualityChoices(editions("a - 640x360 (null 24 fps 500 kbps)"));
    assert.equal(choice?.label, "360p · 500 kbps");
  });

  it("tells equal labels apart by the format id of yt-dlp", () => {
    const labels = qualityChoices(
      editions(
        "96-0 - 1920x1080 muxed-1 (h264 24 fps) (aac)",
        "96-1 - 1920x1080 muxed-2 (h264 24 fps) (aac)",
        "18 - 640x360 muxed-3 (h264 24 fps) (aac)",
      ),
    ).map((choice) => choice.label);
    assert.deepEqual(labels, ["1080p · H.264 · 96-0", "1080p · H.264 · 96-1", "360p · H.264"]);
  });

  it("tells equal labels of an HLS playlist apart by the audio codec", () => {
    const labels = qualityChoices(
      editions(
        "Bitrate: 900 kbps (h264 640x360 25 fps) (aac [LC] 2ch 48000 Hz)",
        "Bitrate: 900 kbps (h264 640x360 25 fps) (eac3 6ch 48000 Hz)",
        "Bitrate: 900 kbps (h264 640x360 25 fps)",
      ),
    ).map((choice) => choice.label);
    assert.deepEqual(labels, [
      "360p · H.264 · 900 kbps · AAC",
      "360p · H.264 · 900 kbps · EAC3",
      "360p · H.264 · 900 kbps",
    ]);
  });

  const NOTE_TITLES: [title: string, label: string][] = [
    ["96-24 - 1920x1080 ((original)) muxed-155 (h264 24 fps) (aac)", "1080p · H.264"],
    [
      "18 - 640x360 (English original (default), 360p) muxed-3 (h264 24 fps) (aac 44100 Hz)",
      "360p · H.264",
    ],
    ["x - 576x1024 (watermarked) muxed-2 (h264) (aac)", "576p · H.264"],
    ["x - 576x1024 (watermarked) (h264)", "576p · H.264"],
    ["x - 576x1024 (watermarked) (h264 60 fps 900 kbps)", "576p60 · H.264 · 900 kbps"],
  ];
  for (const [title, label] of NOTE_TITLES) {
    it(`does not take the note for the codec in "${title}"`, () => {
      assert.equal(qualityChoices(editions(title))[0]?.label, label);
    });
  }

  it("shows a title without a resolution as it is", () => {
    const title = "http_mp3 - audio only (mp3)";
    assert.deepEqual(qualityChoices(editions(title)), [{ id: 0, label: title }]);
  });

  it("leaves out missing parts and names other codecs in upper case", () => {
    const labels = qualityChoices(
      editions("a - 640x360", "b - 640x360 (hevc)", "c - 640x360 (vp8 900 kbps)"),
    ).map((choice) => choice.label);
    assert.deepEqual(labels, ["360p", "360p · H.265", "360p · VP8 · 900 kbps"]);
  });

  it("takes the name from the note of another edition of the same width and height", () => {
    const choices = qualityChoices(
      editions(
        "a - 1920x800 (vp9 24 fps 900 kbps)",
        "b - 1920x800 (1080p) (av1 24 fps 800 kbps)",
        "c - 1280x800 (vp9 24 fps 700 kbps)",
      ),
    );
    assert.deepEqual(
      choices.map(({ label, heading }) => [label, heading]),
      [
        ["1080p · VP9 · 900 kbps", "1080p"],
        ["1080p · AV1 · 800 kbps", "1080p"],
        ["800p · VP9 · 700 kbps", "800p"],
      ],
    );
  });

  it("names a portrait video after its smaller side", () => {
    const [choice] = qualityChoices(editions("a - 1080x1920 (vp9 30 fps 1500 kbps)"));
    assert.equal(choice?.label, "1080p · VP9 · 1.5 Mbps");
  });

  it("groups by resolution, most pixels first, and keeps mpv's order and ids within", () => {
    const choices = qualityChoices(
      editions(
        "a - 1280x720 (vp9 30 fps 700 kbps)",
        "b - 1920x1080 (vp9 30 fps 1000 kbps)",
        "c - 1280x720 (av1 30 fps 900 kbps)",
        "d - 1920x1080 (av1 30 fps 2000 kbps)",
      ),
    );
    assert.deepEqual(choices.map((choice) => choice.id), [1, 3, 0, 2]);
  });

  it("lists unparsed titles last, below their own heading", () => {
    const choices = qualityChoices(
      editions("Edition 1", "a - 640x360 (vp9 30 fps)", "http_mp3 - audio only (mp3)"),
    );
    assert.deepEqual(
      choices.map(({ id, heading }) => [id, heading]),
      [
        [1, "360p"],
        [0, "Other"],
        [2, "Other"],
      ],
    );
  });

  it("sorts an HLS playlist listed worst first, by bitrate within a resolution", () => {
    const choices = qualityChoices(
      editions(
        "Bitrate: 327 kbps (h264 320x180 25 fps)",
        "Bitrate: 900 kbps (h264 640x360 25 fps)",
        "Bitrate: 1.087 Mbps (h264 640x360 25 fps)",
      ),
    );
    assert.deepEqual(choices.map((choice) => choice.id), [2, 1, 0]);
  });
});

describe("trackGroups", () => {
  const tracks = (type: MpvTrack["type"], count: number): MpvTrack[] =>
    Array.from({ length: count }, (_, index) => ({ id: index + 1, type, label: `${index + 1}` }));
  const payload = (changes: Partial<MpvTracks>): MpvTracks => ({
    available: true,
    video: [],
    audio: [],
    sub: [],
    vid: null,
    aid: null,
    sid: null,
    editions: [],
    edition: null,
    ...changes,
  });
  const kinds = (changes: Partial<MpvTracks>) =>
    trackGroups(payload(changes)).map((group) => group.kind);

  it("lists quality, video, audio and subtitles, and only the quality has no Off", () => {
    const groups = trackGroups(
      payload({
        video: tracks("video", 2),
        audio: tracks("audio", 4),
        sub: tracks("sub", 5),
        vid: 2,
        aid: 3,
        sid: 4,
        editions: editions("a - 640x360", "b - 1280x720"),
        edition: 0,
      }),
    );
    assert.deepEqual(
      groups.map(({ kind, label, value, canTurnOff }) => [kind, label, value, canTurnOff]),
      [
        ["edition", "Quality", 0, false],
        ["video", "Video", 2, true],
        ["audio", "Audio", 3, true],
        ["sub", "Subtitles", 4, true],
      ],
    );
    assert.deepEqual(
      groups.map(({ choices }) => choices.map((choice) => choice.id)),
      [[1, 0], [1, 2], [1, 2, 3, 4], [1, 2, 3, 4, 5]],
    );
  });

  it("always lists audio and subtitles", () => {
    assert.deepEqual(kinds({}), ["audio", "sub"]);
  });

  it("lists the qualities from 2 editions on", () => {
    assert.deepEqual(kinds({ editions: editions("a") }), ["audio", "sub"]);
    assert.deepEqual(kinds({ editions: editions("a", "b") }), ["edition", "audio", "sub"]);
  });

  it("lists the video tracks from 2 on", () => {
    assert.deepEqual(kinds({ video: tracks("video", 1) }), ["audio", "sub"]);
    assert.deepEqual(kinds({ video: tracks("video", 2) }), ["video", "audio", "sub"]);
  });
});
