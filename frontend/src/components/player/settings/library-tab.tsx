import { useEffect, useState } from "react";
import {
  CommitInput,
  CommitTextarea,
  SettingRow,
} from "@/components/player/settings/setting-controls";
import { konkikaiApi, type AppSettings } from "@/lib/player/api";
import { refreshFtpConfigured } from "@/lib/player/use-ftp-configured";

type SearchKey =
  | "searchScript"
  | "ftpHost"
  | "ftpDownloadDir"
  | "rcloneRcAddr"
  | "mpvPath"
  | "mpvArgs";

async function saveSetting(key: SearchKey, value: string) {
  const r = await konkikaiApi.setAppSettings({ [key]: value });
  return r.ok ? { ok: true as const, value: r[key] ?? value } : r;
}

/** Where the host finds and downloads media. */
export function LibraryTab() {
  const [directories, setDirectories] = useState<string[]>();
  const [nameRules, setNameRules] = useState<string[]>();
  const [nameRulesError, setNameRulesError] = useState<string>();
  const [settings, setSettings] = useState<AppSettings>();

  useEffect(() => {
    void konkikaiApi.mediaDirectories().then(
      (r) => {
        if (r?.ok && Array.isArray(r.directories)) setDirectories(r.directories);
      },
      () => {},
    );
    void konkikaiApi.nameRules().then(
      (r) => {
        if (!r?.ok || !Array.isArray(r.rules)) return;
        setNameRules(r.rules);
        setNameRulesError(r.error);
      },
      () => {},
    );
    void konkikaiApi.appSettings().then(
      (r) => setSettings(r ?? {}),
      () => {},
    );
  }, []);

  const value = (key: SearchKey) => (settings ? (settings[key] ?? "") : undefined);

  return (
    <>
      <SettingRow
        label="Media directories"
        hint="Where playlist files are looked up by name. One directory per line."
        stacked
      >
        <CommitTextarea
          value={directories}
          placeholder="/path/to/videos"
          save={async (values) => {
            const r = await konkikaiApi.setMediaDirectories(values);
            return r.ok ? { ok: true, value: r.directories } : r;
          }}
        />
      </SettingRow>
      <SettingRow
        label="File name rules"
        hint={
          <>
            Rewrite file names before they are parsed, one rule per line, applied in order:{" "}
            <code>s/pattern/replacement/flags</code> with a Python regular expression,{" "}
            <code>$1</code> or <code>${"{name}"}</code> for groups, and flags <code>g</code>{" "}
            (every match) and <code>i</code> (ignore case).
          </>
        }
        stacked
      >
        <CommitTextarea
          value={nameRules}
          error={nameRulesError}
          placeholder={String.raw`s/^(Example Show) (\d+) - .*?(v\d+)?\.mkv$/$1 - $2$3.mkv/`}
          save={async (values) => {
            const r = await konkikaiApi.setNameRules(values);
            if (!r.ok) return r;
            setNameRulesError(undefined);
            return { ok: true, value: r.rules };
          }}
        />
      </SettingRow>
      <SettingRow label="Search script" hint="Program that prints one path per line for a search.">
        <CommitInput
          value={value("searchScript")}
          placeholder="/path/to/search-script"
          save={(v) => saveSetting("searchScript", v)}
        />
      </SettingRow>
      <SettingRow label="SFTP downloads" stacked>
        <div className="grid gap-3 sm:grid-cols-2">
          <CommitInput
            label="Host"
            value={value("ftpHost")}
            save={async (v) => {
              const r = await saveSetting("ftpHost", v);
              refreshFtpConfigured();
              return r;
            }}
          />
          <CommitInput
            label="Download folder"
            value={value("ftpDownloadDir")}
            save={(v) => saveSetting("ftpDownloadDir", v)}
          />
        </div>
      </SettingRow>
      <SettingRow
        label="mpv binary"
        hint="Empty uses mpv next to the app binary, then PATH. Restart required after change."
      >
        <CommitInput
          value={value("mpvPath")}
          placeholder="mpv"
          save={(v) => saveSetting("mpvPath", v)}
        />
      </SettingRow>
      <SettingRow
        label="mpv arguments"
        hint="Extra flags when starting mpv. IPC flags are ignored as a safety net; --script and friends still apply. Restart required."
      >
        <CommitInput
          value={value("mpvArgs")}
          placeholder="--vo=gpu"
          save={(v) => saveSetting("mpvArgs", v)}
        />
      </SettingRow>
      <SettingRow
        label="rclone address"
        hint={
          <>
            Remote control address, for example <code>127.0.0.1:5572</code>.
          </>
        }
      >
        <CommitInput
          value={value("rcloneRcAddr")}
          placeholder="127.0.0.1:5572"
          save={(v) => saveSetting("rcloneRcAddr", v)}
        />
      </SettingRow>
    </>
  );
}
