export type DownloadStatus = "queued" | "downloading" | "paused" | "done" | "error" | "aborted";

export type DownloadItem = {
  path: string;
  name: string;
  status: DownloadStatus;
  bytes: number;
  total: number | null;
  error: string | null;
  /** A failure that requesting the path again resumes from its partial file. */
  retryable: boolean;
};

/** The last download that playing its partial file resumed; `seq` grows with each one. */
export type PlaybackResume = { path: string; name: string; seq: number };

export type DownloadsPayload = {
  configured: boolean;
  items: DownloadItem[];
  playback_resume?: PlaybackResume | null;
};

export type DownloadIndicator = {
  kind: "idle" | "progress" | "paused" | "done" | "warning";
  fraction: number | null;
};

const PENDING: readonly DownloadStatus[] = ["queued", "downloading", "paused"];

function isPending(item: DownloadItem): boolean {
  return PENDING.includes(item.status);
}

/** `queue` is in the backend's priority order. */
export function groupDownloads(items: DownloadItem[]): {
  queue: DownloadItem[];
  finished: DownloadItem[];
} {
  return {
    queue: items.filter(isPending),
    finished: items.filter((item) => !isPending(item)),
  };
}

function remainingFraction(items: DownloadItem[]): number | null {
  let bytes = 0;
  let total = 0;
  for (const item of items) {
    if (!isPending(item) || item.total === null || item.total <= 0) continue;
    bytes += item.bytes;
    total += item.total;
  }
  if (total === 0) return null;
  return Math.min(1, Math.max(0, bytes / total));
}

export function downloadIndicator(items: DownloadItem[]): DownloadIndicator {
  if (items.length === 0) return { kind: "idle", fraction: null };
  if (items.some((i) => i.status === "queued" || i.status === "downloading")) {
    return { kind: "progress", fraction: remainingFraction(items) };
  }
  if (items.some((i) => i.status === "paused")) return { kind: "paused", fraction: null };
  const failed = items.some((i) => i.status === "error" || i.status === "aborted");
  return { kind: failed ? "warning" : "done", fraction: null };
}

const STATUS_WORDS: readonly [DownloadStatus, string][] = [
  ["downloading", "downloading"],
  ["queued", "queued"],
  ["paused", "paused"],
  ["done", "done"],
  ["error", "failed"],
  ["aborted", "aborted"],
];

/** The overall progress and the number of downloads per status, e.g. `Downloads: 42%, 2 queued`. */
export function downloadsLabel(items: DownloadItem[]): string {
  const parts: string[] = [];
  const { kind, fraction } = downloadIndicator(items);
  if (kind === "progress" && fraction !== null) parts.push(`${Math.floor(fraction * 100)}%`);
  for (const [status, word] of STATUS_WORDS) {
    const count = items.filter((item) => item.status === status).length;
    if (count > 0) parts.push(`${count} ${word}`);
  }
  return parts.length === 0 ? "Downloads" : `Downloads: ${parts.join(", ")}`;
}

/** The queue size in at most two characters, for the progress ring. */
export function queueCountLabel(count: number): string {
  return count >= 10 ? "9+" : String(count);
}

/** The queue index a dragged row lands at; `rowMidpoints` excludes the dragged row. */
export function dropIndex(rowMidpoints: number[], pointerY: number): number {
  return rowMidpoints.filter((midpoint) => midpoint < pointerY).length;
}

function changedTo(
  previous: DownloadItem[],
  next: DownloadItem[],
  statuses: readonly DownloadStatus[],
): DownloadItem[] {
  const before = new Map(previous.map((item) => [item.path, item.status]));
  return next.filter(
    (item) => statuses.includes(item.status) && before.get(item.path) !== item.status,
  );
}

/** `previous` is `null` for the first payload, which only sets the baseline. */
export function newlyFailedDownloads(
  previous: DownloadItem[] | null,
  next: DownloadItem[],
): DownloadItem[] {
  if (previous === null) return [];
  return changedTo(previous, next, ["error"]);
}

export function newlySettledDownloads(
  previous: DownloadItem[] | null,
  next: DownloadItem[],
): boolean {
  if (previous === null) return false;
  return changedTo(previous, next, ["done", "error", "aborted", "paused"]).length > 0;
}

/** `previous` is `null` for the first payload, which only sets the baseline. */
export function newPlaybackResume(
  previous: DownloadsPayload | null,
  next: DownloadsPayload,
): PlaybackResume | null {
  const resume = next.playback_resume ?? null;
  if (previous === null || resume === null) return null;
  return resume.seq === previous.playback_resume?.seq ? null : resume;
}
