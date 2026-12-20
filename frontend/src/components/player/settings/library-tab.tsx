import { useEffect, useState } from "react";
import {
  CommitInput,
  CommitTextarea,
  SettingRow,
} from "@/components/player/settings/setting-controls";
import { konkikaiApi, type AppSettings } from "@/lib/player/api";
import { subscribeTopic } from "@/lib/player/event-stream";
import { refreshFtpConfigured } from "@/lib/player/use-ftp-configured";

type SearchKey =
  | "searchScript"
  | "ftpHost"
  | "ftpDownloadDir"
  | "rcloneRcAddr"
  | "maxConcurrentDownloads"
  | "downloadSpeedLimit"
  | "mpvPath"
  | "mpvArgs";

async function saveSetting(key: SearchKey, value: string) {
  const r = await konkikaiApi.setAppSettings({ [key]: value });
  return r.ok ? { ok: true as const, value: r[key] ?? value } : r;
}

/** Where the host finds and downloads media. */
export function LibraryTab() {
  const [directories, setDirectories] = useState<string[]>();
  const [seriesTitles, setSeriesTitles] = useState<string[]>();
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

  useEffect(() => {
    // Notifications can come in bursts, and responses can arrive out of order:
    // only the latest request may set the list, or an older one could restore a stale list.
    let latest = 0;
    let active = true;
    const loadSeriesTitles = () => {
      const seq = ++latest;
      void konkikaiApi.seriesTitles().then(
        (r) => {
          if (!active || seq !== latest) return;
          if (r?.ok && Array.isArray(r.titles)) setSeriesTitles(r.titles);
        },
        () => {},
      );
    };
    loadSeriesTitles();
    // Reload on a change, so that a title a LAN client added meanwhile
    // is not dropped by the next save from here.
    // The stream does not replay the last value to a late subscriber,
    // so the first message counts as a change; a reconnect repeats one, which costs a reload.
    let lastRev: number | null = null;
    const unsubscribe = subscribeTopic("parsing", (data) => {
      const rev = (data as { rev?: unknown } | null)?.rev;
      if (typeof rev !== "number" || rev === lastRev) return;
      lastRev = rev;
      loadSeriesTitles();
    });
    return () => {
      active = false;
      unsubscribe();
    };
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
        label="Series titles"
        hint="Series whose names the parser gets wrong, for example titles that end in a number. One title per line, spelled as in the file names."
        stacked
      >
        <CommitTextarea
          value={seriesTitles}
          placeholder="Example Show X"
          save={async (values) => {
            const r = await konkikaiApi.setSeriesTitles(values);
            return r.ok ? { ok: true, value: r.titles } : r;
          }}
        />
      </SettingRow>
      <SettingRow
        label="File name rules"
        hint={
          <>
            For names that series titles cannot fix: rewrite file names before they are parsed, one
            rule per line, applied in order: <code>s/pattern/replacement/flags</code> with a Python
            regular expression, <code>$1</code> or <code>${"{name}"}</code> for groups, and flags{" "}
            <code>g</code> (every match) and <code>i</code> (ignore case).
          </>
        }
        stacked
      >
        <CommitTextarea
          value={nameRules}
          error={nameRulesError}
          placeholder={String.raw`s/^(Example Show X) (\d+) - .*?(v\d+)?\.mkv$/$1 - $2$3.mkv/`}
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
          <CommitInput
            label="Parallel downloads"
            value={value("maxConcurrentDownloads")}
            placeholder="2"
            inputMode="numeric"
            save={(v) => saveSetting("maxConcurrentDownloads", v)}
          />
          <CommitInput
            label="Speed limit per download"
            value={value("downloadSpeedLimit")}
            placeholder="unlimited"
            suffix="B/s"
            save={(v) => saveSetting("downloadSpeedLimit", v)}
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
