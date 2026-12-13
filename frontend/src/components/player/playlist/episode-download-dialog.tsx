import { createPortal } from "react-dom";
import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { toast } from "sonner";
import { konkikaiApi } from "@/lib/player/api";
import {
  candidateAction,
  candidateStatusLabel,
  offersAddBelow,
  type EpisodeCandidate,
} from "@/lib/player/episode-candidates";
import type { MediaItem } from "@/lib/player/types";
import { useEscapeKey } from "@/lib/use-escape-key";

const ERROR_MESSAGES: Record<string, string> = {
  unparsable: "Could not read show and episode from this file name",
  parser_unavailable: "aniparse is not installed",
};

type Listing = { candidates: EpisodeCandidate[]; remoteError: string | null };

function basename(path: string): string {
  return path.replace(/\\/g, "/").split("/").pop() || path;
}

/** Starts a candidate's download; resolves whether the backend accepted it. */
async function startDownload(
  candidate: EpisodeCandidate,
  remotePath: string,
  onStarted?: (name: string) => void,
): Promise<boolean> {
  try {
    const res = await konkikaiApi.ftpDownload(remotePath);
    if (!res.ok) {
      toast.error(res.message || res.error || "Download failed");
      return false;
    }
    toast.success(`${res.message || "Queued"}: ${candidate.name}`);
    onStarted?.(candidate.name);
    return true;
  } catch {
    toast.error("Download failed");
    return false;
  }
}

/**
 * Lists the local and remote files of a playlist entry's episode,
 * downloads the chosen one unless it is complete on disk,
 * and offers to add a file other than the entry's own below it.
 * Layering matches ConfirmDialog.
 */
export function EpisodeDownloadDialog({
  item,
  onActionChosen,
  onAddBelow,
  onDownloadStarted,
  onClose,
}: {
  item: MediaItem;
  /** A candidate was picked; the dialog no longer closes on its own. */
  onActionChosen?: () => void;
  /** Insert `name` directly below the entry. */
  onAddBelow: (name: string) => void;
  /** Fired when a download was accepted so the row can turn partial immediately. */
  onDownloadStarted?: (source: string) => void;
  onClose: () => void;
}) {
  const entryName = basename(item.source);
  const [listing, setListing] = useState<Listing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [choosing, setChoosing] = useState<string | null>(null);
  const [addCandidate, setAddCandidate] = useState<EpisodeCandidate | null>(null);
  const mountedRef = useRef(true);
  useEscapeKey(onClose);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    konkikaiApi
      .episodeCandidates(entryName)
      .then((res) => {
        if (cancelled) return;
        if (!res.ok) {
          setError(ERROR_MESSAGES[res.error] ?? `Search failed: ${res.error}`);
          return;
        }
        setListing({ candidates: res.candidates, remoteError: res.remote_error });
      })
      .catch(() => {
        if (!cancelled) setError("Search failed");
      });
    return () => {
      cancelled = true;
    };
  }, [entryName]);

  const choose = async (candidate: EpisodeCandidate) => {
    if (choosing) return;
    const action = candidateAction(candidate);
    if (action === "unavailable") return;
    onActionChosen?.();
    if (action === "download" && candidate.remote_path) {
      setChoosing(candidate.name);
      const started = await startDownload(candidate, candidate.remote_path, (name) => {
        // Mark the playlist row and the downloaded basename so either key matches.
        onDownloadStarted?.(entryName);
        if (name && name !== entryName) onDownloadStarted?.(name);
      });
      if (!mountedRef.current) return;
      setChoosing(null);
      // A failed download never offers a row that would stay red
      if (!started) {
        onClose();
        return;
      }
      // Defer the availability refresh so the optimistic partial is not replaced by a
      // still-missing server answer in the same tick.
      window.setTimeout(() => window.dispatchEvent(new Event("konkikai-media-available")), 400);
    }
    if (offersAddBelow(candidate)) {
      setAddCandidate(candidate);
      return;
    }
    onClose();
  };

  const confirmAdd = () => {
    if (!addCandidate) return;
    onAddBelow(addCandidate.name);
    onClose();
  };

  // z-[70]: above fixed transport (z-50) and settings sheet (z-60)
  return createPortal(
    <div
      data-overlay
      className="fixed inset-0 z-[70] flex items-end justify-center sm:items-center"
    >
      <button
        type="button"
        className="absolute inset-0 bg-black/50"
        aria-label="Close"
        onClick={onClose}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="episode-download-title"
        aria-describedby="episode-download-entry"
        className="relative z-10 flex max-h-[80vh] w-full max-w-lg flex-col rounded-t-2xl border border-border bg-background p-4 pb-[calc(1rem+env(safe-area-inset-bottom,0px))] shadow-xl max-sm:mb-[var(--transport-bar-h)] sm:mb-0 sm:rounded-2xl sm:pb-4"
      >
        <h2 id="episode-download-title" className="text-lg font-semibold tracking-tight">
          {addCandidate ? "Add to playlist?" : "Download episode"}
        </h2>
        <p id="episode-download-entry" className="mt-1 text-sm break-all text-muted-foreground">
          {entryName}
        </p>

        {addCandidate ? (
          <>
            <p className="mt-3 text-sm break-all">
              Add <span className="font-medium">{addCandidate.name}</span> below{" "}
              <span className="font-medium">{entryName}</span>?
            </p>
            <div className="mt-4 flex flex-wrap justify-end gap-2">
              <button
                type="button"
                className="rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary"
                onClick={onClose}
              >
                Don&apos;t add
              </button>
              <button
                type="button"
                className="rounded-lg bg-primary px-3 py-2 text-sm font-medium text-primary-foreground hover:opacity-90"
                onClick={confirmAdd}
                autoFocus
              >
                Add below
              </button>
            </div>
          </>
        ) : (
          <>
            <div className="mt-3 min-h-0 flex-1 overflow-y-auto">
              {error ? (
                <p className="text-sm text-destructive">{error}</p>
              ) : !listing ? (
                <div className="flex justify-center py-6">
                  <Loader2 className="size-5 animate-spin text-muted-foreground" aria-hidden />
                  <span className="sr-only">Searching</span>
                </div>
              ) : (
                <CandidateList
                  listing={listing}
                  choosing={choosing}
                  onChoose={(c) => void choose(c)}
                />
              )}
            </div>
            <div className="mt-2 flex justify-end">
              <button
                type="button"
                className="rounded-lg px-3 py-2 text-sm text-muted-foreground hover:bg-secondary"
                onClick={onClose}
                autoFocus
              >
                Cancel
              </button>
            </div>
          </>
        )}
      </div>
    </div>,
    document.body,
  );
}

function CandidateList({
  listing,
  choosing,
  onChoose,
}: {
  listing: Listing;
  choosing: string | null;
  onChoose: (candidate: EpisodeCandidate) => void;
}) {
  return (
    <>
      {listing.remoteError ? (
        <p className="mb-2 text-xs text-muted-foreground">
          FTP search unavailable: {listing.remoteError}
        </p>
      ) : null}
      {listing.candidates.length === 0 ? (
        <p className="text-sm text-muted-foreground">No matching files</p>
      ) : (
        <div className="flex flex-col gap-2">
          {listing.candidates.map((c) => (
            <button
              key={c.name}
              type="button"
              disabled={choosing != null || candidateAction(c) === "unavailable"}
              className="flex items-start gap-2 rounded-lg bg-secondary px-3 py-2 text-left text-sm hover:bg-secondary/80 disabled:cursor-not-allowed disabled:opacity-50"
              onClick={() => onChoose(c)}
            >
              <span className="min-w-0 flex-1 break-all">{c.name}</span>
              <span className="flex shrink-0 flex-col items-end gap-1">
                {choosing === c.name ? (
                  <Loader2 className="size-3.5 animate-spin text-muted-foreground" aria-hidden />
                ) : null}
                {c.exact ? <Badge>playlist file</Badge> : null}
                <Badge>{candidateStatusLabel(c)}</Badge>
              </span>
            </button>
          ))}
        </div>
      )}
    </>
  );
}

function Badge({ children }: { children: string }) {
  return (
    <span className="rounded-full border border-border px-1.5 text-[10px] font-semibold uppercase leading-4 tracking-wide text-muted-foreground">
      {children}
    </span>
  );
}
