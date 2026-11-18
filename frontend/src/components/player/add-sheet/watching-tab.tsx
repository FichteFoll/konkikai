import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { toast } from "sonner";
import { ShowPicker, type ShowPick } from "@/components/player/add-sheet/show-picker";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { konkikaiApi } from "@/lib/player/api";
import type { MediaItem } from "@/lib/player/types";
import type { AnilistAccountStatus } from "@/lib/player/use-anilist-account";
import { useFtpConfigured } from "@/lib/player/use-ftp-configured";

const WATCHING_EXTRAS_KEY = "konkikai-anilist-watching-extras";

function loadWatchingExtras(): string[] {
  try {
    const raw = localStorage.getItem(WATCHING_EXTRAS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    return Array.isArray(parsed)
      ? parsed.filter((x): x is string => typeof x === "string" && x.trim().length > 0)
      : [];
  } catch {
    return [];
  }
}

function saveWatchingExtras(extras: string[]) {
  try {
    localStorage.setItem(WATCHING_EXTRAS_KEY, JSON.stringify(extras));
  } catch {
    /* ignore */
  }
}

/** Names the account whose progress is followed, or why it is not known. */
function AccountLine({
  accountName,
  accountStatus,
  onRetry,
}: {
  accountName: string;
  accountStatus: AnilistAccountStatus;
  onRetry: () => void;
}) {
  if (accountName) {
    return (
      <p className="text-sm">
        Next episodes follow the progress of <strong className="font-medium">{accountName}</strong>.
      </p>
    );
  }
  if (accountStatus === "loading") {
    return <p className="text-sm text-muted-foreground">Checking the AniList login…</p>;
  }
  if (accountStatus === "failed") {
    return (
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm text-destructive">Could not check the AniList login.</p>
        <Button type="button" variant="secondary" size="sm" className="shrink-0" onClick={onRetry}>
          Retry
        </Button>
      </div>
    );
  }
  return (
    <p className="text-sm text-destructive">
      The AniList login reports no account name. Log in again in the settings.
    </p>
  );
}

function showsFromResponse(res: {
  shows?: Array<{
    mediaId: number;
    title?: string;
    coverImage?: string | null;
    format?: string | null;
    seasonYear?: number | null;
    episodes?: number | null;
    files?: ShowPick["files"];
  }>;
}): ShowPick[] {
  return (res.shows || []).map((s) => ({
    id: s.mediaId,
    title: s.title || "Untitled",
    coverImage: s.coverImage,
    format: s.format,
    seasonYear: s.seasonYear,
    episodes: s.episodes,
    files: s.files || [],
  }));
}

/** Adds the next episodes of the shows on the AniList watching list. */
export function WatchingTab({
  accountName,
  accountStatus,
  onRetry,
  onAdd,
  onAdded,
  onBusyChange,
}: {
  /** The logged-in AniList account; empty until its status loaded. */
  accountName: string;
  accountStatus: AnilistAccountStatus;
  /** Loads the AniList status again after it failed. */
  onRetry: () => void;
  onAdd: (value: string) => MediaItem | null;
  /** Called after files were added, unless the tab has unmounted meanwhile. */
  onAdded: () => void;
  onBusyChange: (busy: boolean) => void;
}) {
  const { configured: sftpConfigured } = useFtpConfigured();
  const [count, setCount] = useState("1");
  const [includeFtp, setIncludeFtp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [extras, setExtras] = useState(loadWatchingExtras);
  const [extraInput, setExtraInput] = useState("");
  const [shows, setShows] = useState<ShowPick[] | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(() => new Set());
  const mountedRef = useRef(false);

  useEffect(() => {
    onBusyChange(busy);
  }, [busy, onBusyChange]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      onBusyChange(false);
    };
  }, [onBusyChange]);

  useEffect(() => {
    if (!sftpConfigured) setIncludeFtp(false);
  }, [sftpConfigured]);

  const updateExtras = (update: (prev: string[]) => string[]) => {
    setExtras((prev) => {
      const next = update(prev);
      if (next !== prev) saveWatchingExtras(next);
      return next;
    });
  };

  const fetchCandidates = async () => {
    // Treat a pending username as Add user only after a successful fetch.
    const pending = extraInput.trim();
    let nextExtras = extras;
    if (pending && !extras.some((x) => x.toLowerCase() === pending.toLowerCase())) {
      nextExtras = [...extras, pending];
    }
    const n = Math.max(1, Math.min(20, Number(count) || 1));
    setBusy(true);
    try {
      const res = await konkikaiApi.anilistWatchingNext({
        username: accountName,
        count: n,
        includeFtp: sftpConfigured && includeFtp,
        extraUsernames: nextExtras,
      });
      if (!res.ok) {
        toast.error(res.message || res.error || "AniList request failed");
        return;
      }
      if (pending) {
        updateExtras(() => nextExtras);
        setExtraInput("");
      }
      const nextShows = showsFromResponse(res);
      if (nextShows.length === 0) {
        const skipN = res.skipped?.length ?? 0;
        toast.message(
          skipN
            ? `No files found · ${skipN} skipped`
            : "No next-episode files found for the watching list",
        );
        setShows([]);
        setSelectedIds(new Set());
        return;
      }
      setShows(nextShows);
      setSelectedIds(new Set(nextShows.map((s) => s.id)));
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not load watching episodes");
    } finally {
      setBusy(false);
    }
  };

  const confirmAdd = () => {
    if (!shows) return;
    let added = 0;
    for (const show of shows) {
      if (!selectedIds.has(show.id)) continue;
      for (const file of show.files) {
        if (file.path && onAdd(file.path)) added += 1;
      }
    }
    toast.success(`Added ${added} file${added === 1 ? "" : "s"}`);
    if (added > 0 && mountedRef.current) onAdded();
    setShows(null);
    setSelectedIds(new Set());
  };

  return (
    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pt-3 pb-4">
      <div role="status">
        <AccountLine accountName={accountName} accountStatus={accountStatus} onRetry={onRetry} />
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        Extra usernames only keep shows that appear on every watching list.
      </p>
      <label className="mt-3 flex flex-col gap-1 text-xs">
        <span className="text-muted-foreground">Episodes per show</span>
        <Input
          type="number"
          min={1}
          max={20}
          value={count}
          onChange={(e) => setCount(e.target.value)}
          className="h-9"
          disabled={busy || shows !== null}
        />
      </label>
      <div className="mt-3 space-y-1.5">
        <p className="text-xs text-muted-foreground">Also require these users (watching)</p>
        {extras.length > 0 ? (
          <ul className="flex flex-wrap gap-1.5">
            {extras.map((u) => (
              <li
                key={u}
                className="inline-flex items-center gap-1 rounded-full border border-border bg-secondary/40 px-2 py-0.5 text-xs"
              >
                {u}
                <button
                  type="button"
                  className="text-muted-foreground hover:text-foreground"
                  aria-label={`Remove ${u}`}
                  onClick={() => updateExtras((prev) => prev.filter((x) => x !== u))}
                >
                  <X className="size-3" />
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const name = extraInput.trim();
            if (!name) return;
            updateExtras((prev) =>
              prev.some((x) => x.toLowerCase() === name.toLowerCase()) ? prev : [...prev, name],
            );
            setExtraInput("");
          }}
        >
          <Input
            value={extraInput}
            onChange={(e) => setExtraInput(e.target.value)}
            placeholder="AniList username"
            className="h-9 text-sm"
            autoComplete="off"
            disabled={busy || shows !== null}
          />
          <Button type="submit" variant="secondary" size="sm" className="shrink-0" disabled={busy || shows !== null}>
            Add user
          </Button>
        </form>
      </div>
      {sftpConfigured ? (
        <label className="mt-3 flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={includeFtp}
            onChange={(e) => setIncludeFtp(e.target.checked)}
            className="size-4 rounded border-border"
            disabled={busy || shows !== null}
          />
          Also search SFTP (add filenames only)
        </label>
      ) : null}

      {shows !== null ? (
        <>
          {shows.length > 0 ? (
            <ShowPicker
              shows={shows}
              selectedIds={selectedIds}
              onChange={setSelectedIds}
              disabled={busy}
            />
          ) : (
            <p className="mt-3 text-sm text-muted-foreground">Nothing to add.</p>
          )}
          <div className="mt-4 flex gap-2">
            <Button
              type="button"
              variant="secondary"
              className="flex-1"
              disabled={busy}
              onClick={() => {
                setShows(null);
                setSelectedIds(new Set());
              }}
            >
              Back
            </Button>
            <Button
              type="button"
              className="flex-1"
              disabled={busy || selectedIds.size === 0}
              onClick={confirmAdd}
            >
              Add
            </Button>
          </div>
        </>
      ) : (
        <Button
          type="button"
          className="mt-4 w-full"
          disabled={busy || !accountName}
          onClick={() => void fetchCandidates()}
        >
          {busy ? "Working…" : "Next"}
        </Button>
      )}
    </div>
  );
}
