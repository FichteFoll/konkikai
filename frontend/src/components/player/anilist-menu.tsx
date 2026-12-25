import { useState } from "react";
import { toast } from "sonner";
import { AnilistIcon } from "@/components/player/anilist-icon";
import { AnilistTokenField } from "@/components/player/anilist-token-field";
import { ToggleRow } from "@/components/player/settings/setting-controls";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { describeNoticeReason } from "@/lib/player/anilist-hold";
import { konkikaiApi, type AnilistNotice, type AnilistSyncState } from "@/lib/player/api";
import { useAnilistLogin, type AnilistAuthChange } from "@/lib/player/use-anilist-login";
import { cn } from "@/lib/utils";

const FEATURE_DESCRIPTION =
  "Watching an episode past the progress rule sets your AniList progress, " +
  "moves the show to Watching or Completed and asks for a score after the last episode.";

type MenuState = "on" | "off" | "blocked" | "notice" | "loggedOut";

const TRIGGER_TONE: Record<MenuState, string> = {
  on: "border-2 border-al-teal bg-al-teal/15 text-al-teal hover:bg-al-teal/25",
  off: "",
  blocked: "border-2 border-al-amber text-al-amber hover:bg-al-amber/10",
  notice: "border-2 border-al-red text-al-red hover:bg-al-red/10",
  loggedOut: "border-dashed bg-transparent text-fg-subtle",
};

function menuState(
  loggedIn: boolean,
  sync: AnilistSyncState | null,
  watchEnabled: boolean,
  notice: AnilistNotice | null,
): MenuState {
  if (!loggedIn) return notice ? "notice" : "loggedOut";
  if (!watchEnabled) return "blocked";
  return sync?.enabled ? "on" : "off";
}

function triggerLabel(state: MenuState, username: string): string {
  switch (state) {
    case "on":
      return `AniList: updating ${username}'s list`;
    case "off":
      return `AniList: updates off for ${username}`;
    case "blocked":
      return "AniList: updates off for every account";
    case "notice":
      return "AniList: log in again";
    case "loggedOut":
      return "AniList: not logged in";
  }
}

/** Header button for this browser's AniList account; opens its details, switch and login. */
export function AnilistMenu({
  loggedIn,
  username,
  sync,
  watchEnabled,
  isLocal,
  notice,
  onAuthChange,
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
  onAuthChange: (state: AnilistAuthChange) => void;
  /** Called after a toggle, to refetch the AniList status. */
  onChanged: () => void;
  onOpenSettings: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [switching, setSwitching] = useState(false);
  const login = useAnilistLogin({ loggedIn, onAuthChange });
  const state = menuState(loggedIn, sync, watchEnabled, notice);
  const label = triggerLabel(state, username);

  const toggle = (enabled: boolean) => {
    setSwitching(true);
    void konkikaiApi
      .anilistSetSync(enabled)
      .then(
        (r) => {
          if (!r?.ok) toast.error(r?.error || "Could not switch AniList updates");
        },
        () => toast.error("Could not switch AniList updates"),
      )
      .finally(() => {
        setSwitching(false);
        onChanged();
      });
  };

  const openSettings = () => {
    setOpen(false);
    onOpenSettings();
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="secondary"
          size="icon"
          aria-label={label}
          title={label}
          className={cn("relative shrink-0", TRIGGER_TONE[state])}
        >
          <AnilistIcon className="size-4" />
          {state === "notice" ? (
            <span
              aria-hidden
              className="absolute -top-1 -right-1 size-2.5 rounded-full bg-al-red ring-2 ring-background"
            />
          ) : null}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="flex w-80 max-w-[calc(100vw-2rem)] flex-col p-0">
        <div className="flex flex-col gap-2 p-3">
          <div className="flex items-center gap-2">
            <AnilistIcon className="size-4" />
            <h3 className="min-w-0 flex-1 truncate text-sm font-medium">
              {loggedIn ? (
                <>
                  AniList <span className="font-mono font-normal">{username}</span>
                </>
              ) : (
                "AniList"
              )}
            </h3>
          </div>
          <p className="text-xs text-muted-foreground">{FEATURE_DESCRIPTION}</p>

          {loggedIn ? (
            <ToggleRow
              label="Update my list"
              hint={syncHint(sync, watchEnabled, isLocal)}
              checked={watchEnabled && Boolean(sync?.enabled)}
              disabled={!watchEnabled || !sync || switching}
              onChange={toggle}
            />
          ) : (
            <div className="flex flex-col gap-2 pt-1">
              {notice ? (
                <div className="flex items-center gap-2 rounded-lg border border-destructive/60 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                  <p className="min-w-0 flex-1">
                    The login of {notice.username} {describeNoticeReason(notice.reason)}.
                  </p>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="shrink-0"
                    disabled={login.busy}
                    onClick={() => void login.logout({ quiet: true })}
                  >
                    Dismiss
                  </Button>
                </div>
              ) : null}
              <Button
                type="button"
                variant="secondary"
                disabled={login.busy}
                onClick={login.startLogin}
              >
                {notice ? "Log in again" : "Log in"}
              </Button>
              {login.pinMode ? (
                <>
                  <p className="text-xs text-muted-foreground">
                    Copy the access token shown by AniList and paste it here.
                  </p>
                  <AnilistTokenField
                    value={login.tokenPaste}
                    busy={login.busy}
                    onChange={login.setTokenPaste}
                    onSubmit={() => void login.submitToken()}
                  />
                </>
              ) : null}
            </div>
          )}
        </div>
        <div className="flex justify-between gap-2 border-t border-border p-2">
          <Button type="button" variant="ghost" size="sm" onClick={openSettings}>
            Settings
          </Button>
          {loggedIn ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={login.busy}
              onClick={() => void login.logout()}
            >
              Log out
            </Button>
          ) : null}
        </div>
      </PopoverContent>
    </Popover>
  );
}

function syncHint(sync: AnilistSyncState | null, watchEnabled: boolean, isLocal: boolean) {
  if (!watchEnabled) {
    return isLocal
      ? "Off for every account. Switch it on with 'Update AniList from playback' in the settings."
      : "Switched off on the host for every account.";
  }
  if (sync?.enabled && sync.holders.length) return `Kept on by ${sync.holders.join(", ")}.`;
  return undefined;
}
