import { useState } from "react";
import { toast } from "sonner";
import { playerctlApi, type AnilistNotice, type AnilistSyncState } from "@/lib/player/api";

const PILL_BASE = "inline-flex shrink-0 items-center gap-1.5 rounded-md border px-2 py-1 text-xs";

/** AniList logo, path taken from Simple Icons (https://simpleicons.org/?q=anilist). */
function AnilistIcon() {
  return (
    <svg
      role="img"
      aria-label="AniList"
      viewBox="0 0 24 24"
      fill="currentColor"
      className="size-3.5 shrink-0"
    >
      <path d="M24 17.53v2.421c0 .71-.391 1.101-1.1 1.101h-5l-.057-.165L11.84 3.736c.106-.502.46-.788 1.053-.788h2.422c.71 0 1.1.391 1.1 1.1v12.38H22.9c.71 0 1.1.392 1.1 1.101zM11.034 2.947l6.337 18.104h-4.918l-1.052-3.131H6.019l-1.077 3.131H0L6.361 2.948h4.673zm-.66 10.96-1.69-5.014-1.541 5.015h3.23z" />
    </svg>
  );
}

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
        <AnilistIcon />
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
          <AnilistIcon />
          <span className="max-w-[8rem] truncate">{username}</span>
        </>
      ) : (
        <>
          <span aria-hidden>○</span>
          <AnilistIcon />
          <span>off</span>
        </>
      )}
    </button>
  );
}
