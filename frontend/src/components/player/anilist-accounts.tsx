import { useCallback, useEffect, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/player/confirm-dialog";
import { SettingBadge, SettingRow } from "@/components/player/settings/setting-controls";
import { konkikaiApi, type AnilistAccount } from "@/lib/player/api";
import { subscribeTopic } from "@/lib/player/event-stream";

function deviceSummary(account: AnilistAccount): string {
  return account.devices.map((d) => (d.holding ? `● ${d.label}` : d.label)).join(", ");
}

/** The host's list of every logged-in AniList account, in Settings, AniList. */
export function AnilistAccounts() {
  const [accounts, setAccounts] = useState<AnilistAccount[]>([]);
  const [removing, setRemoving] = useState<AnilistAccount | null>(null);
  const requestId = useRef(0);
  const mounted = useRef(true);

  const load = useCallback(() => {
    const id = ++requestId.current;
    void konkikaiApi
      .anilistAccounts()
      .then((r) => {
        if (!mounted.current || id !== requestId.current) return;
        if (r?.ok && Array.isArray(r.accounts)) setAccounts(r.accounts);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    mounted.current = true;
    load();
    const unsubscribe = subscribeTopic("anilist", load);
    return () => {
      mounted.current = false;
      unsubscribe();
    };
  }, [load]);

  const toggle = (account: AnilistAccount) => {
    konkikaiApi
      .anilistAccountSync(account.userId, !account.enabled)
      .then(load)
      .catch(() => toast.error("Could not change AniList updates"));
  };

  const remove = (account: AnilistAccount) => {
    // Optimistic: a failed follow-up poll must not resurrect a deleted row.
    setAccounts((prev) => prev.filter((a) => a.userId !== account.userId));
    konkikaiApi
      .anilistAccountRemove(account.userId)
      .then(load)
      .catch(() => {
        toast.error("Could not remove the AniList account");
        load();
      });
  };

  return (
    <SettingRow
      label="Accounts"
      hint="Every account logged in on this konkikai, with its devices."
      badge={<SettingBadge>{accounts.length}</SettingBadge>}
      stacked
    >
      {accounts.length === 0 ? (
        <p className="text-xs text-muted-foreground">No AniList accounts connected.</p>
      ) : (
        <ul className="space-y-2">
          {accounts.map((a) => (
            <li
              key={a.userId}
              className="flex flex-col gap-0.5 rounded-lg bg-secondary/40 px-2.5 py-1.5 text-sm"
            >
              <div className="flex items-center gap-2">
                {a.avatar ? (
                  <img src={a.avatar} alt="" className="size-5 shrink-0 rounded-full" />
                ) : null}
                <span className="min-w-0 flex-1 truncate font-medium">
                  {a.username}
                  {a.host ? (
                    <span className="ml-1 text-xs font-normal text-muted-foreground">(host)</span>
                  ) : null}
                </span>
                <button
                  type="button"
                  aria-pressed={a.enabled}
                  className={
                    a.enabled
                      ? "inline-flex items-center gap-1.5 rounded-md border border-playing/60 bg-playing/15 px-2 py-1 text-xs font-semibold text-playing"
                      : "inline-flex items-center gap-1.5 rounded-md border border-border bg-secondary px-2 py-1 text-xs font-medium"
                  }
                  onClick={() => toggle(a)}
                >
                  {a.enabled ? (
                    <span className="size-1.5 animate-pulse rounded-full bg-playing" aria-hidden />
                  ) : null}
                  {a.enabled ? "on" : "off"}
                </button>
                <button
                  type="button"
                  aria-label="Remove AniList account"
                  className="rounded-md p-1.5 text-muted-foreground hover:bg-secondary"
                  onClick={() => setRemoving(a)}
                >
                  <Trash2 className="size-4" />
                </button>
              </div>
              {/*
                `here` is this host page's browser id, not whether a remote device is
                logged in. Only warn when a host session exists but this page lost it;
                mobile-only accounts already list their devices below.
              */}
              {a.host && a.here === false ? (
                <span className="text-xs text-amber-600 dark:text-amber-400">
                  This host page is not logged in. Log in above to reconnect.
                </span>
              ) : null}
              {a.devices.length > 0 ? (
                <span className="text-xs text-muted-foreground">{deviceSummary(a)}</span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {removing ? (
        <ConfirmDialog
          title={`Remove ${removing.username}?`}
          message="Deletes the stored AniList tokens of all its devices. They have to log in again."
          confirmLabel="Remove"
          onConfirm={() => remove(removing)}
          onClose={() => setRemoving(null)}
        />
      ) : null}
    </SettingRow>
  );
}
