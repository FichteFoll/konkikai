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
import { describeNoticeReason } from "@/lib/player/anilist-hold";
import { ANILIST_TITLE_LANGUAGE_OPTIONS } from "@/lib/player/anilist-title-language";
import { playerctlApi, type AnilistNotice, type SimulplaySettings } from "@/lib/player/api";
import { parsePercentField } from "@/lib/player/percent-field";
import { usePlayerStore } from "@/lib/player/store";
import { cn } from "@/lib/utils";

/**
 * Same public OAuth client Trackma uses. response_type=token leads to the AniList pin page
 * with #access_token=... in the URL (no client secret, no per-user config).
 * https://github.com/z411/trackma/blob/master/trackma/utils.py
 */
const ANILIST_AUTHORIZE_URL =
  "https://anilist.co/api/v2/oauth/authorize?client_id=537&response_type=token";

/** Accept a bare JWT access token (AniList tokens start with eyJ). */
function extractAccessToken(raw: string): string | null {
  const s = raw.trim();
  if (!s) return null;
  const token = (s.split(/[\s&]+/)[0] ?? s).trim();
  if (token.startsWith("eyJ") && token.length >= 20) return token;
  // Fallback: long opaque token without eyJ prefix
  if (/^[A-Za-z0-9._\-|]+$/.test(token) && token.length >= 40) return token;
  return null;
}

/** A JWT access token from the clipboard, if it holds one. */
async function readClipboardToken(): Promise<string | null> {
  if (!navigator.clipboard?.readText) return null;
  try {
    const text = (await navigator.clipboard.readText()).trim();
    // AniList access tokens are JWTs (header starts with eyJ). Ignore URLs / other junk.
    if (!text.startsWith("eyJ")) return null;
    // Take the first whitespace-delimited token in case the user copied extra text
    const token = text.split(/[\s&]+/)[0] ?? text;
    return token.length < 20 ? null : token;
  } catch {
    // Permission denied or insecure context; the user can paste manually.
    return null;
  }
}

export type AnilistTabProps = {
  username: string;
  loggedIn: boolean;
  /** Why this browser's AniList login was dropped by the server. */
  notice: AnilistNotice | null;
  onUsername: (value: string) => void;
  /** Notify parent when this device's AniList session changes. */
  onAuthChange?: (state: { loggedIn: boolean; username?: string }) => void;
};

/** This browser's AniList login and the progress rule shared by every device. */
export function AnilistTab({
  username,
  loggedIn,
  notice,
  onUsername,
  onAuthChange,
}: AnilistTabProps) {
  const [busy, setBusy] = useState(false);
  const [pinMode, setPinMode] = useState(false);
  const [tokenPaste, setTokenPaste] = useState("");
  const [reloadStatus, setReloadStatus] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (!reloadStatus?.ok) return;
    const id = window.setTimeout(() => setReloadStatus(null), 4000);
    return () => window.clearTimeout(id);
  }, [reloadStatus]);

  // When returning from the AniList tab, pull a JWT token from the clipboard into the field.
  useEffect(() => {
    if (!pinMode || loggedIn) return;
    const pull = () => {
      void readClipboardToken().then((token) => {
        if (token) setTokenPaste(token);
      });
    };
    const onVis = () => {
      if (document.visibilityState === "visible") pull();
    };
    window.addEventListener("focus", pull);
    document.addEventListener("visibilitychange", onVis);
    // Also try once when pin mode opens (user may already have a token)
    pull();
    return () => {
      window.removeEventListener("focus", pull);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [pinMode, loggedIn]);

  const startLogin = () => {
    // Open immediately on the click gesture so mobile/desktop popup blockers allow it.
    const w = window.open(ANILIST_AUTHORIZE_URL, "_blank", "noopener,noreferrer");
    setPinMode(true);
    setTokenPaste("");
    if (!w) {
      toast.error(
        "Pop-up blocked. Allow pop-ups or open anilist.co/api/v2/oauth/authorize?client_id=537&response_type=token",
      );
    } else {
      toast("Log in on AniList, copy the access token, then return here");
    }
  };

  const submitToken = async () => {
    const token = extractAccessToken(tokenPaste);
    if (!token) {
      toast.error("Need an AniList access token (starts with eyJ)");
      return;
    }
    setBusy(true);
    try {
      const res = await playerctlApi.anilistLoginWithToken(token);
      if (!res.ok) {
        toast.error(res.error || "Login failed");
        return;
      }
      setPinMode(false);
      setTokenPaste("");
      if (res.username) onUsername(res.username);
      onAuthChange?.({ loggedIn: true, username: res.username });
      toast.success(res.username ? `AniList: logged in as ${res.username}` : "AniList: logged in");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Login failed");
    } finally {
      setBusy(false);
    }
  };

  /** Also clears a notice on the server, which is all a dismissal needs. */
  const logout = async ({ quiet = false } = {}) => {
    setBusy(true);
    try {
      await playerctlApi.anilistLogout();
    } catch {
      /* ignore */
    } finally {
      setBusy(false);
      onAuthChange?.({ loggedIn: false });
      setPinMode(false);
      if (!quiet) toast("AniList: logged out");
    }
  };

  const reloadLists = async () => {
    setBusy(true);
    setReloadStatus(null);
    try {
      const res = await playerctlApi.anilistCacheFlush();
      if (!res.ok) {
        setReloadStatus({ ok: false, text: res.error || "Could not reload the lists" });
        return;
      }
      window.dispatchEvent(new Event("pctl-anilist-cache-flushed"));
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
              onClick={() => (loggedIn ? void logout() : startLogin())}
            >
              {loggedIn ? "Log out" : "Log in"}
            </Button>
          </div>
          {pinMode && !loggedIn ? (
            <div className="flex gap-2">
              <Input
                value={tokenPaste}
                onChange={(e) => setTokenPaste(e.target.value)}
                placeholder="Access token (eyJ...)"
                aria-label="AniList access token"
                autoComplete="off"
                className="min-w-0 flex-1 font-mono text-sm"
                onKeyDown={(e) => {
                  if (e.key === "Enter") void submitToken();
                }}
              />
              <Button
                type="button"
                className="shrink-0"
                disabled={busy || !tokenPaste.trim()}
                onClick={() => void submitToken()}
              >
                Confirm
              </Button>
            </div>
          ) : null}
        </div>
      </SettingRow>

      <TitleLanguageSetting />

      <ProgressSettings />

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
  const r = await playerctlApi.setSimulplaySettings({ [key]: parsed.value });
  return r.ok ? { ok: true, value: r[key] ?? parsed.value } : r;
}

function parseSyncSetting(value: string | undefined): boolean {
  return !["0", "false", "no", "off"].includes((value ?? "").trim().toLowerCase());
}

/** When playback updates the AniList progress; shared by every device. */
function ProgressSettings() {
  // The switch stops updates for every account; LAN users switch only their own, with the AniList pill.
  const isLocal = usePlayerStore((s) => s.isLocal);
  const [settings, setSettings] = useState<SimulplaySettings>();
  const [sync, setSync] = useState(true);
  // Field errors go below the sentence so that a message does not reflow its words.
  const [errorContainer, setErrorContainer] = useState<HTMLDivElement | null>(null);

  useEffect(() => {
    void playerctlApi.simulplaySettings().then(
      (r) => {
        setSettings(r ?? {});
        setSync(parseSyncSetting(r?.anilistSync));
      },
      () => {},
    );
  }, []);

  const toggleSync = (on: boolean) => {
    setSync(on);
    void playerctlApi.setSimulplaySettings({ anilistSync: on ? "1" : "0" }).then((r) => {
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
          hint="Applies to every account. Accounts can opt out with the AniList button."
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
