import { useState } from "react";
import { toast } from "sonner";
import { AnilistIcon } from "@/components/player/anilist-icon";
import { playerctlApi, type AnilistNotice, type AnilistSyncState } from "@/lib/player/api";

const PILL_BASE = "inline-flex shrink-0 items-center gap-1.5 rounded-md border px-2 py-1 text-xs";

/** What the account switch controls, for the tooltip. */
const INTEGRATION_DESCRIPTION =
  "Episodes watched here past the configured share of their length set the AniList progress, " +
  "move the show to Watching or Completed, and ask for a score after the final episode. " +
  "Covers and playlist colors stay while logged in.";

function syncTitle(username: string, sync: AnilistSyncState) {
  const state = sync.enabled
    ? `AniList updates on for ${username}${sync.holders.length ? ` (on via ${sync.holders.join(", ")})` : ""}.`
    : `AniList updates off for ${username}.`;
  const action = sync.enabled
    ? "Click to stop updating your list."
    : "Click to update your list again.";
  return `${state}\n${INTEGRATION_DESCRIPTION}\n${action}`;
}

export function AnilistPill({
  loggedIn,
  username,
  sync,
  watchEnabled,
  isLocal,
  notice,
  onChanged,
  onOpenSettings,
}: {
  loggedIn: boolean;
  username: string;
  sync: AnilistSyncState | null;
  /** False while the host's settings stop progress updates for every account. */
  watchEnabled: boolean;
  isLocal: boolean;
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

  if (!watchEnabled) {
    // The account switch would change nothing here, so the pill only explains.
    return (
      <button
        type="button"
        aria-disabled={!isLocal}
        title={
          isLocal
            ? "AniList progress updates are off for every account.\nClick to switch them on with 'Update AniList from playback' in the AniList tab of the settings."
            : "AniList progress updates are switched off on the host, so nothing is written to AniList for any account."
        }
        className={`${PILL_BASE} border-amber-500/60 bg-amber-500/10 font-medium text-amber-700 dark:text-amber-300`}
        onClick={isLocal ? onOpenSettings : undefined}
      >
        <span aria-hidden>○</span>
        <AnilistIcon label="AniList" />
        <span>{isLocal ? "off in settings" : "off on host"}</span>
      </button>
    );
  }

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
      title={syncTitle(username, sync)}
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
          <AnilistIcon label="AniList" />
          <span className="max-w-[8rem] truncate">{username}</span>
        </>
      ) : (
        <>
          <span aria-hidden>○</span>
          <AnilistIcon label="AniList" />
          <span>off</span>
        </>
      )}
    </button>
  );
}
