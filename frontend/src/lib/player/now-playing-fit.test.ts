import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { fitNowPlaying, PANEL_MIN_PX, THUMBNAIL_MIN_PX, type FitInput } from "./now-playing-fit.ts";

const GAP = 20;
const FIXED = 300;

/** A 320 px wide video column; `available` is the height left after the fixed blocks. */
function video(available: number, overrides: Partial<FitInput> = {}): FitInput {
  return {
    columnHeight: available + FIXED + GAP,
    columnWidth: 320,
    fixedHeight: FIXED,
    gap: GAP,
    fixedCount: 2,
    thumbnailAspect: 16 / 9,
    thumbnailMaxWidth: 320,
    ...overrides,
  };
}

const NATURAL = 320 / (16 / 9); // 180

describe("fitNowPlaying", () => {
  it("shows the natural thumbnail and the panel when both fit", () => {
    assert.deepEqual(fitNowPlaying(video(NATURAL + GAP + PANEL_MIN_PX + GAP)), {
      thumbnailHeight: NATURAL,
      showPanel: true,
    });
  });

  it("shrinks the thumbnail to keep the panel at its minimum height", () => {
    assert.deepEqual(fitNowPlaying(video(THUMBNAIL_MIN_PX + 50 + GAP + PANEL_MIN_PX + GAP)), {
      thumbnailHeight: THUMBNAIL_MIN_PX + 50,
      showPanel: true,
    });
  });

  it("shrinks the thumbnail down to exactly its minimum height", () => {
    assert.deepEqual(fitNowPlaying(video(THUMBNAIL_MIN_PX + GAP + PANEL_MIN_PX + GAP)), {
      thumbnailHeight: THUMBNAIL_MIN_PX,
      showPanel: true,
    });
  });

  it("hides the thumbnail before the panel", () => {
    assert.deepEqual(fitNowPlaying(video(THUMBNAIL_MIN_PX - 1 + GAP + PANEL_MIN_PX + GAP)), {
      thumbnailHeight: null,
      showPanel: true,
    });
    assert.deepEqual(fitNowPlaying(video(PANEL_MIN_PX + GAP)), {
      thumbnailHeight: null,
      showPanel: true,
    });
  });

  it("hides the panel and lets the thumbnail use the space again", () => {
    assert.deepEqual(fitNowPlaying(video(PANEL_MIN_PX + GAP - 1)), {
      thumbnailHeight: PANEL_MIN_PX - 1,
      showPanel: false,
    });
  });

  it("keeps the thumbnail at its natural size when the panel is hidden", () => {
    assert.deepEqual(
      fitNowPlaying(video(PANEL_MIN_PX + GAP - 1, { columnWidth: 200, thumbnailMaxWidth: 200 })),
      {
        thumbnailHeight: 200 / (16 / 9),
        showPanel: false,
      },
    );
  });

  it("shows neither when even the minimum thumbnail does not fit", () => {
    assert.deepEqual(fitNowPlaying(video(THUMBNAIL_MIN_PX + GAP - 1)), {
      thumbnailHeight: null,
      showPanel: false,
    });
  });

  it("caps an audio thumbnail by its maximum width and square aspect", () => {
    const input = video(448 + GAP + PANEL_MIN_PX + GAP, {
      columnWidth: 600,
      thumbnailAspect: 1,
      thumbnailMaxWidth: 448,
    });
    assert.deepEqual(fitNowPlaying(input), { thumbnailHeight: 448, showPanel: true });
  });

  it("shows nothing in a zero-size column", () => {
    assert.deepEqual(
      fitNowPlaying({
        columnHeight: 0,
        columnWidth: 0,
        fixedHeight: 0,
        gap: GAP,
        fixedCount: 2,
        thumbnailAspect: 16 / 9,
        thumbnailMaxWidth: 0,
      }),
      { thumbnailHeight: null, showPanel: false },
    );
  });
});
