import { useEffect, useRef, useState } from "react";
import { Check, Download, Pause, RotateCw, TriangleAlert } from "lucide-react";
import { toast } from "sonner";
import { DownloadQueue } from "@/components/player/download-queue";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { playerctlApi } from "@/lib/player/api";
import {
  downloadIndicator,
  downloadsLabel,
  groupDownloads,
  newlyFailedDownloads,
  newlySettledDownloads,
  newPlaybackResume,
  queueCountLabel,
  type DownloadIndicator,
  type DownloadItem,
  type DownloadsPayload,
} from "@/lib/player/downloads";
import {
  isStreamOpen,
  streamHasTopic,
  subscribeOpen,
  subscribeTopic,
} from "@/lib/player/event-stream";
import { formatFileSize } from "@/lib/player/format";
import { showSystemNotification } from "@/lib/player/system-notifications";

const RING_RADIUS = 9;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

function announceTransitions(
  previousPayload: DownloadsPayload | null,
  nextPayload: DownloadsPayload,
) {
  const previous = previousPayload?.items ?? null;
  const next = nextPayload.items;
  const resume = newPlaybackResume(previousPayload, nextPayload);
  if (resume) toast(`Resuming download of ${resume.name}`);
  for (const item of newlyFailedDownloads(previous, next)) {
    const error = item.error ?? "Unknown error";
    toast.error(`Download failed: ${item.name}`, { description: error });
    void showSystemNotification("Download failed", {
      body: `${item.name}: ${error}`,
      tag: `download-${item.path}`,
    }).catch((err) => console.debug("[downloads] system notification failed", err));
  }
  if (newlySettledDownloads(previous, next)) {
    window.dispatchEvent(new Event("simulplay-media-available"));
  }
}

/** Header button with the aggregate download state; opens the queue and finished downloads. */
export function DownloadsButton() {
  const [payload, setPayload] = useState<DownloadsPayload | null>(null);
  const previousRef = useRef<DownloadsPayload | null>(null);

  // Downloads streamed when possible, else polled.
  useEffect(() => {
    let cancelled = false;
    let intervalId: number | undefined;
    let fetchesIssued = 0;
    // A fetch issued before the latest pushed payload may answer with an older list,
    // which would report the same failure twice once the stream catches up.
    let lastStaleFetch = 0;
    const apply = (data: DownloadsPayload | undefined) => {
      if (cancelled || !data || !Array.isArray(data.items)) return;
      announceTransitions(previousRef.current, data);
      previousRef.current = data;
      setPayload(data);
    };
    const tick = () => {
      const fetchNumber = ++fetchesIssued;
      void playerctlApi.ftpDownloads().then(
        (data) => {
          if (fetchNumber > lastStaleFetch) apply(data);
        },
        () => {},
      );
    };
    const syncPolling = () => {
      const streamed = isStreamOpen() && streamHasTopic("downloads");
      if (streamed && intervalId !== undefined) {
        window.clearInterval(intervalId);
        intervalId = undefined;
      } else if (!streamed && intervalId === undefined) {
        intervalId = window.setInterval(tick, 2000);
      }
    };
    // Unconditional: a snapshot streamed before this effect subscribed is lost,
    // and the backend does not resend an unchanged list.
    tick();
    syncPolling();
    const unsubscribeTopic = subscribeTopic("downloads", (data) => {
      lastStaleFetch = fetchesIssued;
      apply(data as DownloadsPayload);
    });
    const unsubscribeOpen = subscribeOpen(syncPolling);
    return () => {
      cancelled = true;
      unsubscribeTopic();
      unsubscribeOpen();
      window.clearInterval(intervalId);
    };
  }, []);

  if (!payload || (!payload.configured && payload.items.length === 0)) return null;

  const { items } = payload;
  const indicator = downloadIndicator(items);
  const { queue, finished } = groupDownloads(items);
  const active = queue.filter((item) => item.status !== "paused").length;
  const label = downloadsLabel(items);

  const clearFinished = () => {
    void playerctlApi.ftpClearDownloads().catch((err: unknown) => {
      toast.error("Could not clear completed downloads", {
        description: err instanceof Error ? err.message : String(err),
      });
    });
  };

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button type="button" variant="secondary" size="icon" aria-label={label} title={label}>
          <IndicatorIcon indicator={indicator} queued={active} />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="flex w-80 max-w-[calc(100vw-2rem)] flex-col p-0">
        <div className="flex max-h-[60dvh] flex-col gap-3 overflow-y-auto p-2">
          {items.length === 0 ? (
            <p className="px-1 py-4 text-center text-sm text-muted-foreground">No downloads</p>
          ) : null}
          {queue.length > 0 ? (
            <section className="flex flex-col gap-1">
              <SectionHeading>Queue</SectionHeading>
              <DownloadQueue items={queue} />
            </section>
          ) : null}
          {finished.length > 0 ? (
            <section className="flex flex-col gap-1">
              <SectionHeading>Finished</SectionHeading>
              <ul className="flex flex-col gap-1">
                {finished.map((item) => (
                  <FinishedRow key={item.path} item={item} />
                ))}
              </ul>
            </section>
          ) : null}
        </div>
        <div className="flex justify-end border-t border-border p-2">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={finished.length === 0}
            onClick={clearFinished}
          >
            Clear completed
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

function IndicatorIcon({ indicator, queued }: { indicator: DownloadIndicator; queued: number }) {
  switch (indicator.kind) {
    case "idle":
      return <Download className="size-4" />;
    case "paused":
      return <Pause className="size-4" />;
    case "done":
      return <Check className="size-4" />;
    case "warning":
      return <TriangleAlert className="size-4 text-amber-700 dark:text-amber-300" />;
    case "progress":
      return <ProgressRing fraction={indicator.fraction} queued={queued} />;
  }
}

function ProgressRing({ fraction, queued }: { fraction: number | null; queued: number }) {
  const arc = fraction === null ? RING_CIRCUMFERENCE / 4 : RING_CIRCUMFERENCE * fraction;
  return (
    <span className="relative inline-flex size-6 items-center justify-center" aria-hidden>
      <QueueRingArc arc={arc} spinning={fraction === null} />
      <span className="text-[0.5625rem] leading-none font-semibold tabular-nums">
        {queueCountLabel(queued)}
      </span>
    </span>
  );
}

// A sibling of the count, so that the count does not spin with an indeterminate ring.
function QueueRingArc({ arc, spinning }: { arc: number; spinning: boolean }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={spinning ? "absolute inset-0 size-6 animate-spin" : "absolute inset-0 size-6"}
      fill="none"
      stroke="currentColor"
      strokeWidth={2.5}
    >
      <circle cx={12} cy={12} r={RING_RADIUS} className="opacity-25" />
      <circle
        cx={12}
        cy={12}
        r={RING_RADIUS}
        strokeLinecap="round"
        strokeDasharray={`${arc} ${RING_CIRCUMFERENCE}`}
        transform="rotate(-90 12 12)"
        className="transition-[stroke-dasharray] duration-500"
      />
    </svg>
  );
}

function SectionHeading({ children }: { children: string }) {
  return (
    <h3 className="px-1 text-xs font-medium tracking-widest text-muted-foreground uppercase">
      {children}
    </h3>
  );
}

function FinishedRow({ item }: { item: DownloadItem }) {
  return (
    <li className="flex items-center gap-1.5 px-1 py-1.5">
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <p className="truncate text-sm" title={item.name}>
          {item.name}
        </p>
        {item.status === "done" ? (
          <p className="text-xs text-muted-foreground">
            Done - {formatFileSize(item.total ?? item.bytes)}
          </p>
        ) : item.status === "error" ? (
          <p className="truncate text-xs text-destructive" title={item.error ?? undefined}>
            Failed: {item.error ?? "Unknown error"}
          </p>
        ) : (
          <p className="text-xs text-muted-foreground">Aborted</p>
        )}
      </div>
      {item.retryable ? <RetryButton path={item.path} /> : null}
    </li>
  );
}

/** Requests the path again, which resumes the failed download from its partial file. */
function RetryButton({ path }: { path: string }) {
  const [busy, setBusy] = useState(false);

  // A repeated request for a download that is already queued is harmless.
  const retry = () => {
    setBusy(true);
    void playerctlApi
      .ftpDownload(path)
      .then(
        (result) => {
          if (result.ok) return;
          toast.error("Could not resume download", {
            description: result.error ?? result.message,
          });
        },
        (err: unknown) => {
          toast.error("Could not resume download", {
            description: err instanceof Error ? err.message : String(err),
          });
        },
      )
      .finally(() => setBusy(false));
  };

  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      aria-label="Resume download"
      title="Resume download"
      disabled={busy}
      onClick={retry}
    >
      <RotateCw className="size-4" />
    </Button>
  );
}
