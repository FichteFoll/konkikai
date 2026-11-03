import { useState } from "react";
import { X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { playerctlApi } from "@/lib/player/api";
import type { MediaItem } from "@/lib/player/types";
import { useEscapeKey } from "@/lib/use-escape-key";

const WATCHING_EXTRAS_KEY = "pctl-anilist-watching-extras";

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

/** Adds the next episodes of the shows on the AniList watching list. */
export function AddFromWatchingDialog({
  anilistUsername,
  onAdd,
  onClose,
  onAdded,
}: {
  anilistUsername: string;
  onAdd: (value: string) => MediaItem | null;
  onClose: () => void;
  /** Called after files were added. */
  onAdded: () => void;
}) {
  const [count, setCount] = useState("1");
  const [includeFtp, setIncludeFtp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [extras, setExtras] = useState(loadWatchingExtras);
  const [extraInput, setExtraInput] = useState("");
  useEscapeKey(() => {
    if (!busy) onClose();
  });

  const updateExtras = (update: (prev: string[]) => string[]) => {
    setExtras((prev) => {
      const next = update(prev);
      if (next !== prev) saveWatchingExtras(next);
      return next;
    });
  };

  const submit = async () => {
    const n = Math.max(1, Math.min(20, Number(count) || 1));
    const user = anilistUsername.trim();
    if (!user) {
      toast.error("Set an AniList username in settings first");
      return;
    }
    setBusy(true);
    try {
      const res = await playerctlApi.anilistWatchingNext({
        username: user,
        count: n,
        includeFtp,
        extraUsernames: extras,
      });
      if (!res.ok) {
        toast.error(res.message || res.error || "AniList request failed");
        return;
      }
      let added = 0;
      for (const row of res.added || []) {
        if (row.path && onAdd(row.path)) added += 1;
      }
      const ftpN = res.ftpStarted?.length ?? 0;
      const skipN = res.skipped?.length ?? 0;
      toast.success(
        `Added ${added} file${added === 1 ? "" : "s"}` +
          (ftpN ? ` · ${ftpN} FTP download${ftpN === 1 ? "" : "s"}` : "") +
          (skipN ? ` · ${skipN} skipped` : ""),
      );
      onClose();
      if (added > 0) onAdded();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not add from watching");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4">
      <div
        className="w-full max-w-sm rounded-xl border border-border bg-background p-4 shadow-lg"
        role="dialog"
        aria-label="Add from AniList watching"
      >
        <p className="text-sm font-medium">Add from watching</p>
        <p className="mt-1 text-xs text-muted-foreground">
          Next episodes use <span className="font-medium text-foreground">your</span> list progress.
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
            />
            <Button type="submit" variant="secondary" size="sm" className="shrink-0">
              Add user
            </Button>
          </form>
        </div>
        <label className="mt-3 flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={includeFtp}
            onChange={(e) => setIncludeFtp(e.target.checked)}
            className="size-4 rounded border-border"
          />
          Also search FTP (download + add)
        </label>
        <div className="mt-4 flex justify-end gap-2">
          <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button type="button" size="sm" disabled={busy} onClick={() => void submit()}>
            {busy ? "Working…" : "Add"}
          </Button>
        </div>
      </div>
    </div>
  );
}
