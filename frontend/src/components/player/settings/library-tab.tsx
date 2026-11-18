import { useEffect, useState } from "react";
import {
  CommitInput,
  CommitTextarea,
  SettingRow,
} from "@/components/player/settings/setting-controls";
import { konkikaiApi, type AppSettings } from "@/lib/player/api";
import { refreshFtpConfigured } from "@/lib/player/use-ftp-configured";

type SearchKey = "searchScript" | "ftpHost" | "ftpDownloadDir" | "rcloneRcAddr";

async function saveSetting(key: SearchKey, value: string) {
  const r = await konkikaiApi.setAppSettings({ [key]: value });
  return r.ok ? { ok: true as const, value: r[key] ?? value } : r;
}

/** Where the host finds and downloads media. */
export function LibraryTab() {
  const [directories, setDirectories] = useState<string[]>();
  const [settings, setSettings] = useState<AppSettings>();

  useEffect(() => {
    void konkikaiApi.mediaDirectories().then(
      (r) => {
        if (r?.ok && Array.isArray(r.directories)) setDirectories(r.directories);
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
            save={(v) => {
              void saveSetting("ftpHost", v).then(() => refreshFtpConfigured());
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
