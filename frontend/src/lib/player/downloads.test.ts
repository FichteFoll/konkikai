import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  downloadIndicator,
  downloadsLabel,
  dropIndex,
  groupDownloads,
  newlyFailedDownloads,
  newPlaybackResume,
  newlySettledDownloads,
  queueCountLabel,
  type DownloadItem,
  type DownloadStatus,
} from "./downloads.ts";

function item(
  path: string,
  status: DownloadStatus,
  bytes = 0,
  total: number | null = null,
): DownloadItem {
  const failed = status === "error";
  return {
    path,
    name: path,
    status,
    bytes,
    total,
    error: failed ? "boom" : null,
    retryable: failed,
  };
}

describe("downloadIndicator", () => {
  it("is idle without items", () => {
    assert.deepEqual(downloadIndicator([]), { kind: "idle", fraction: null });
  });

  it("is indeterminate for queued items without a total", () => {
    assert.deepEqual(downloadIndicator([item("a", "queued")]), {
      kind: "progress",
      fraction: null,
    });
  });

  it("counts queued, downloading and paused items with a total", () => {
    const items = [
      item("a", "downloading", 50, 100),
      item("b", "queued", 0, 100),
      item("c", "paused", 30, 100),
    ];
    assert.deepEqual(downloadIndicator(items), { kind: "progress", fraction: 80 / 300 });
  });

  it("ignores items without a total in both sums", () => {
    const items = [item("a", "downloading", 500), item("b", "queued", 25, 100)];
    assert.deepEqual(downloadIndicator(items), { kind: "progress", fraction: 0.25 });
  });

  it("clamps the fraction to 1", () => {
    assert.deepEqual(downloadIndicator([item("a", "downloading", 200, 100)]), {
      kind: "progress",
      fraction: 1,
    });
  });

  it("is paused when only paused and finished items remain", () => {
    const items = [item("a", "paused", 10, 100), item("b", "done", 100, 100)];
    assert.deepEqual(downloadIndicator(items), { kind: "paused", fraction: null });
  });

  it("is done when everything is done", () => {
    assert.deepEqual(downloadIndicator([item("a", "done", 1, 1), item("b", "done", 1, 1)]), {
      kind: "done",
      fraction: null,
    });
  });

  it("warns for done plus aborted", () => {
    assert.deepEqual(downloadIndicator([item("a", "done"), item("b", "aborted")]), {
      kind: "warning",
      fraction: null,
    });
  });

  it("warns for done plus error", () => {
    assert.deepEqual(downloadIndicator([item("a", "done"), item("b", "error")]), {
      kind: "warning",
      fraction: null,
    });
  });
});

describe("groupDownloads", () => {
  it("splits into queue and finished and keeps the input order", () => {
    const items = [
      item("a", "downloading"),
      item("b", "queued"),
      item("c", "paused"),
      item("d", "error"),
      item("e", "done"),
      item("f", "aborted"),
    ];
    const { queue, finished } = groupDownloads(items);
    assert.deepEqual(
      queue.map((i) => i.path),
      ["a", "b", "c"],
    );
    assert.deepEqual(
      finished.map((i) => i.path),
      ["d", "e", "f"],
    );
  });
});

describe("dropIndex", () => {
  const mids = [10, 30, 50];

  it("is 0 above all rows", () => {
    assert.equal(dropIndex(mids, 0), 0);
  });

  it("counts the midpoints above the pointer", () => {
    assert.equal(dropIndex(mids, 35), 2);
  });

  it("is the row count below all rows", () => {
    assert.equal(dropIndex(mids, 100), 3);
  });
});

describe("newlyFailedDownloads", () => {
  it("reports nothing for the first payload", () => {
    assert.deepEqual(newlyFailedDownloads(null, [item("a", "error")]), []);
  });

  it("reports downloading -> error", () => {
    const next = [item("a", "error")];
    assert.deepEqual(newlyFailedDownloads([item("a", "downloading")], next), next);
  });

  it("reports absent -> error", () => {
    const next = [item("a", "error")];
    assert.deepEqual(newlyFailedDownloads([], next), next);
  });

  it("does not report error -> error", () => {
    assert.deepEqual(newlyFailedDownloads([item("a", "error")], [item("a", "error")]), []);
  });

  it("does not report downloading -> aborted", () => {
    assert.deepEqual(newlyFailedDownloads([item("a", "downloading")], [item("a", "aborted")]), []);
  });
});

describe("newlySettledDownloads", () => {
  it("is false for the first payload", () => {
    assert.equal(newlySettledDownloads(null, [item("a", "done")]), false);
  });

  it("is true for downloading -> done", () => {
    assert.equal(newlySettledDownloads([item("a", "downloading")], [item("a", "done")]), true);
  });

  it("is true for downloading -> paused", () => {
    assert.equal(newlySettledDownloads([item("a", "downloading")], [item("a", "paused")]), true);
  });

  it("is false for done -> done", () => {
    assert.equal(newlySettledDownloads([item("a", "done")], [item("a", "done")]), false);
  });
});

describe("newPlaybackResume", () => {
  const resume = (seq: number) => ({ path: "/dir/a.mkv", name: "a.mkv", seq });
  const payload = (seq: number | null) => ({
    configured: true,
    items: [],
    playback_resume: seq === null ? null : resume(seq),
  });

  it("reports nothing for the first payload", () => {
    assert.equal(newPlaybackResume(null, payload(1)), null);
  });

  it("reports a resume that appears", () => {
    assert.deepEqual(newPlaybackResume(payload(null), payload(1)), resume(1));
  });

  it("reports a resume with a new seq", () => {
    assert.deepEqual(newPlaybackResume(payload(1), payload(2)), resume(2));
  });

  it("does not report a re-sent resume", () => {
    assert.equal(newPlaybackResume(payload(1), payload(1)), null);
  });

  it("reports nothing without a resume", () => {
    assert.equal(newPlaybackResume(payload(null), payload(null)), null);
  });
});

describe("queueCountLabel", () => {
  it("shows counts below ten", () => {
    assert.equal(queueCountLabel(1), "1");
    assert.equal(queueCountLabel(9), "9");
  });

  it("caps at 9+", () => {
    assert.equal(queueCountLabel(10), "9+");
    assert.equal(queueCountLabel(123), "9+");
  });
});

describe("downloadsLabel", () => {
  it("is plain without downloads", () => {
    assert.equal(downloadsLabel([]), "Downloads");
  });

  it("lists the progress and the counts per status", () => {
    const items = [
      item("a", "downloading", 30, 100),
      item("b", "queued", 0, 100),
      item("c", "queued"),
      item("d", "paused", 50, 100),
      item("e", "done", 100, 100),
      item("f", "error"),
    ];
    assert.equal(
      downloadsLabel(items),
      "Downloads: 26%, 1 downloading, 2 queued, 1 paused, 1 done, 1 failed",
    );
  });

  it("leaves out an unknown progress", () => {
    assert.equal(downloadsLabel([item("a", "queued")]), "Downloads: 1 queued");
  });

  it("leaves out the progress when nothing runs", () => {
    assert.equal(downloadsLabel([item("a", "paused", 50, 100)]), "Downloads: 1 paused");
  });
});
