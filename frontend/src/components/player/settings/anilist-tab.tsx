import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  CommitInput,
  SelectSetting,
  SettingRow,
  ToggleRow,
  type FieldSaveResult,
} from "@/components/player/settings/setting-controls";
import { AnilistAccounts } from "@/components/player/anilist-accounts";
import { AnilistTokenField } from "@/components/player/anilist-token-field";
import { describeNoticeReason } from "@/lib/player/anilist-hold";
import { ANILIST_TITLE_LANGUAGE_OPTIONS } from "@/lib/player/anilist-title-language";
import { konkikaiApi, type AnilistNotice, type AppSettings } from "@/lib/player/api";
import { parsePercentField } from "@/lib/player/percent-field";
import { usePlayerStore } from "@/lib/player/store";
import { useAnilistLogin, type AnilistAuthChange } from "@/lib/player/use-anilist-login";
import { cn } from "@/lib/utils";

export type AnilistTabProps = {
  username: string;
  loggedIn: boolean;
  /** Why this browser's AniList login was dropped by the server. */
  notice: AnilistNotice | null;
  onUsername: (value: string) => void;
  /** Notify parent when this device's AniList session changes. */
  onAuthChange?: (state: AnilistAuthChange) => void;
};

/** This browser's AniList login, the progress rule shared by every device and, on the host, all accounts. */
export function AnilistTab({
  username,
  loggedIn,
  notice,
  onUsername,
  onAuthChange,
}: AnilistTabProps) {
  const login = useAnilistLogin({
    loggedIn,
    onAuthChange: (state) => {
      if (state.username) onUsername(state.username);
      onAuthChange?.(state);
    },
  });
  const { busy, setBusy, logout } = login;
  const isLocal = usePlayerStore((s) => s.isLocal);
  const [reloadStatus, setReloadStatus] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (!reloadStatus?.ok) return;
    const id = window.setTimeout(() => setReloadStatus(null), 4000);
    return () => window.clearTimeout(id);
  }, [reloadStatus]);

  const reloadLists = async () => {
    setBusy(true);
    setReloadStatus(null);
    try {
      const res = await konkikaiApi.anilistCacheFlush();
      if (!res.ok) {
        setReloadStatus({ ok: false, text: res.error || "Could not reload the lists" });
        return;
      }
      window.dispatchEvent(new Event("konkikai-anilist-cache-flushed"));
      setReloadStatus({
        ok: true,
        text:
          typeof res.ingestedEntries === "number"
            ? `Reloaded ${res.ingestedEntries} entries`
            : "Reloaded",
      });
    } catch (e) {
      setReloadStatus({
        ok: false,
        text: e instanceof Error ? e.message : "Could not reload the lists",
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <SettingRow label="Account" stacked>
        <div className="space-y-2">
          {notice && !loggedIn ? (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/60 bg-destructive/10 px-3 py-2 text-xs text-destructive">
              <p className="min-w-0 flex-1">
                Your AniList login {describeNoticeReason(notice.reason)}. Log in again.
              </p>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="shrink-0"
                disabled={busy}
                onClick={() => void logout({ quiet: true })}
              >
                Dismiss
              </Button>
            </div>
          ) : null}
          <div className="flex items-center gap-2">
            {loggedIn ? (
              <p className="min-w-0 flex-1 truncate text-sm">
                Logged in as <span className="font-mono">{username || "unknown user"}</span>
              </p>
            ) : (
              <Input
                value={username}
                onChange={(e) => onUsername(e.target.value.trimStart())}
                onBlur={(e) => onUsername(e.target.value.trim())}
                placeholder="AniList username"
                aria-label="AniList username"
                autoComplete="username"
                autoCapitalize="off"
                spellCheck={false}
                className="min-w-0 flex-1 font-mono text-sm"
              />
            )}
            <Button
              type="button"
              variant="secondary"
              className="shrink-0"
              disabled={busy}
              onClick={() => (loggedIn ? void logout() : login.startLogin())}
            >
              {loggedIn ? "Log out" : "Log in"}
            </Button>
          </div>
          {login.pinMode ? (
            <AnilistTokenField
              value={login.tokenPaste}
              busy={busy}
              onChange={login.setTokenPaste}
              onSubmit={() => void login.submitToken()}
            />
          ) : null}
        </div>
      </SettingRow>

      <TitleLanguageSetting />

      <ProgressSettings />

      {isLocal ? <AnilistAccounts /> : null}

      {loggedIn ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 py-3">
          <Button
            type="button"
            variant="secondary"
            disabled={busy}
            onClick={() => void reloadLists()}
          >
            Reload AniList lists
          </Button>
          <span
            aria-live="polite"
            className={cn(
              "text-xs",
              reloadStatus?.ok ? "text-muted-foreground" : "text-destructive",
            )}
          >
            {reloadStatus?.text}
          </span>
        </div>
      ) : null}
    </>
  );
}

/** Which name playlist rows of matched shows display; per browser. */
function TitleLanguageSetting() {
  const language = usePlayerStore((s) => s.anilistTitleLanguage);
  const setLanguage = usePlayerStore((s) => s.setAnilistTitleLanguage);
  return (
    <SelectSetting
      label="Show titles"
      hint="Name of matched shows in the playlist. Parsed keeps the title read from the file name."
      value={language}
      options={ANILIST_TITLE_LANGUAGE_OPTIONS}
      onChange={setLanguage}
    />
  );
}

type PercentKey = "anilistPositionPercent" | "anilistPlayedPercent";

function validatePercent(raw: string): string | null {
  const parsed = parsePercentField(raw);
  return parsed.ok ? null : parsed.error;
}

async function savePercent(key: PercentKey, raw: string): Promise<FieldSaveResult<string>> {
  const parsed = parsePercentField(raw);
  if (!parsed.ok) return parsed;
  const r = await konkikaiApi.setAppSettings({ [key]: parsed.value });
  return r.ok ? { ok: true, value: r[key] ?? parsed.value } : r;
}

function parseSyncSetting(value: string | undefined): boolean {
  return !["0", "false", "no", "off"].includes((value ?? "").trim().toLowerCase());
}

/** When playback updates the AniList progress; shared by every device. */
function ProgressSettings() {
  // The switch stops updates for every account; LAN users switch only their own, in the AniList menu.
  const isLocal = usePlayerStore((s) => s.isLocal);
  const [settings, setSettings] = useState<AppSettings>();
  const [sync, setSync] = useState(true);
  // Field errors go below the sentence so that a message does not reflow its words.
  const [errorContainer, setErrorContainer] = useState<HTMLDivElement | null>(null);

  useEffect(() => {
    void konkikaiApi.appSettings().then(
      (r) => {
        setSettings(r ?? {});
        setSync(parseSyncSetting(r?.anilistSync));
      },
      () => {},
    );
  }, []);

  const toggleSync = (on: boolean) => {
    setSync(on);
    void konkikaiApi.setAppSettings({ anilistSync: on ? "1" : "0" }).then((r) => {
      if (r.ok) return;
      setSync(!on);
      toast.error(r.error);
    });
  };

  const value = (key: PercentKey) => (settings ? (settings[key] ?? "") : undefined);

  return (
    <>
      <SettingRow label="Progress rule" stacked>
        <div className="flex flex-wrap items-start gap-x-1.5 text-sm [&>span]:leading-9">
          <span>Mark an episode watched at</span>
          <PercentInput
            label="Percentage of the length that marks an episode watched"
            placeholder="50"
            value={value("anilistPositionPercent")}
            save={(v) => savePercent("anilistPositionPercent", v)}
            errorContainer={errorContainer}
          />
          <span>of its length,</span>
          <span>if at least</span>
          <PercentInput
            label="Percentage of the length that must have been played"
            placeholder="25"
            value={value("anilistPlayedPercent")}
            save={(v) => savePercent("anilistPlayedPercent", v)}
            errorContainer={errorContainer}
          />
          <span>was actually played</span>
        </div>
        <div ref={setErrorContainer} />
      </SettingRow>
      {isLocal ? (
        <ToggleRow
          label="Update AniList from playback"
          hint="Applies to every account. Accounts can opt out in the AniList menu of the header."
          checked={sync}
          disabled={!settings}
          onChange={toggleSync}
        />
      ) : null}
    </>
  );
}

/** A number field inside the progress rule sentence; empty means the server default. */
function PercentInput({
  label,
  placeholder,
  value,
  save,
  errorContainer,
}: {
  label: string;
  placeholder: string;
  value: string | undefined;
  save: (value: string) => Promise<FieldSaveResult<string>>;
  errorContainer: HTMLElement | null;
}) {
  return (
    <CommitInput
      ariaLabel={label}
      value={value}
      inputMode="numeric"
      placeholder={placeholder}
      validate={validatePercent}
      save={save}
      className="w-auto"
      inputClassName="w-14 text-center"
      suffix={<span className="pl-0.5 text-sm">%</span>}
      errorContainer={errorContainer}
    />
  );
}
