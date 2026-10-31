import { useState } from "react";
import { toast } from "sonner";
import { playerctlApi, type AnilistNotice, type AnilistSyncState } from "@/lib/player/api";

const PILL_BASE =
  "inline-flex shrink-0 items-center gap-1.5 rounded-md border px-2 py-1 text-xs";

export function AnilistPill({
  loggedIn,
  username,
  sync,
  notice,
  onChanged,
  onOpenSettings,
}: {
  loggedIn: boolean;
  username: string;
  sync: AnilistSyncState | null;
  notice: AnilistNotice | null;
  /** Called after a toggle, to refetch the AniList status. */
  onChanged: () => void;
  onOpenSettings: () => void;
}) {
  const [busy, setBusy] = useState(false);

  if (!loggedIn) {
    if (!notice) return null;
    return (
      <button
        type="button"
        className={`${PILL_BASE} border-destructive/60 bg-destructive/10 font-semibold text-destructive`}
        onClick={onOpenSettings}
      >
        AniList: log in again
      </button>
    );
  }
  if (!sync) return null;

  const toggle = () => {
    setBusy(true);
    void playerctlApi
      .anilistSetSync(!sync.enabled)
      .then(
        (r) => {
          if (!r?.ok) toast.error(r?.error || "Could not switch AniList updates");
        },
        () => toast.error("Could not switch AniList updates"),
      )
      .finally(() => {
        setBusy(false);
        onChanged();
      });
  };

  return (
    <button
      type="button"
      aria-pressed={sync.enabled}
      disabled={busy}
      title={sync.holders.length ? `on via ${sync.holders.join(", ")}` : undefined}
      className={
        sync.enabled
          ? `${PILL_BASE} border-playing/60 bg-playing/15 font-semibold text-playing`
          : `${PILL_BASE} border-border bg-secondary font-medium`
      }
      onClick={toggle}
    >
      {sync.enabled ? (
        <>
          <span aria-hidden className="animate-pulse">
            ●
          </span>
          <span>AniList:</span>
          <span className="max-w-[8rem] truncate">{username}</span>
        </>
      ) : (
        <>
          <span aria-hidden>○</span>
          <span>AniList off</span>
        </>
      )}
    </button>
  );
}
