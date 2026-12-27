import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import {
  CommitInput,
  CommitTextarea,
  SettingRow,
  ToggleRow,
} from "@/components/player/settings/setting-controls";
import { Button } from "@/components/ui/button";
import { konkikaiApi, type AppSettings, type LinkTitles } from "@/lib/player/api";
import { subscribeTopic } from "@/lib/player/event-stream";
import { refreshFtpConfigured } from "@/lib/player/use-ftp-configured";

type SearchKey =
  | "searchScript"
  | "ftpIndexRoot"
  | "ftpHost"
  | "ftpUser"
  | "ftpDownloadDir"
  | "maxConcurrentDownloads"
  | "downloadSpeedLimit";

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
  const [passwordSaved, setPasswordSaved] = useState(false);

  // Each server and username has a password of its own.
  const loadPasswordSaved = useCallback(() => {
    void konkikaiApi.ftpPassword().then(
      (r) => setPasswordSaved(r?.saved === true),
      () => setPasswordSaved(false),
    );
  }, []);

  const savePassword = async (password: string) => {
    const r = await konkikaiApi.setFtpPassword(password);
    if (!r.ok) return r;
    setPasswordSaved(r.saved);
    return { ok: true as const, value: "" };
  };

  const removePassword = async () => {
    const r = await savePassword("");
    if (!r.ok) toast.error(r.error);
  };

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
    loadPasswordSaved();
  }, [loadPasswordSaved]);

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
      <LinkTitlesGroup />
      <SettingRow
        label="Search script"
        hint="Optional. Program that prints one path per line for a search. Without it, konkikai reads the SFTP server itself, starting at the search folder below."
      >
        <CommitInput
          value={value("searchScript")}
          placeholder="/path/to/search-script"
          save={(v) => saveSetting("searchScript", v)}
        />
      </SettingRow>
      <SettingRow
        label="SFTP downloads"
        hint="The password is kept in the keyring of your system. Leave the username empty to use the login in .netrc."
        stacked
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <CommitInput
            label="Host"
            value={value("ftpHost")}
            save={async (v) => {
              const r = await saveSetting("ftpHost", v);
              refreshFtpConfigured();
              loadPasswordSaved();
              return r;
            }}
          />
          <CommitInput
            label="Username"
            value={value("ftpUser")}
            placeholder="from .netrc"
            save={async (v) => {
              const r = await saveSetting("ftpUser", v);
              loadPasswordSaved();
              return r;
            }}
          />
          <CommitInput
            label="Password"
            password
            value=""
            placeholder={passwordSaved ? "saved" : undefined}
            suffix={
              passwordSaved ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="ml-2"
                  onClick={() => void removePassword()}
                >
                  Remove
                </Button>
              ) : undefined
            }
            save={savePassword}
          />
          <CommitInput
            label="Search folder"
            value={value("ftpIndexRoot")}
            placeholder="home folder"
            save={(v) => saveSetting("ftpIndexRoot", v)}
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
            suffix={<span className="pl-2 text-sm whitespace-nowrap">B/s</span>}
            save={(v) => saveSetting("downloadSpeedLimit", v)}
          />
        </div>
      </SettingRow>
    </>
  );
}

/** Whether links in the playlist get their real titles, and on which hosts. */
function LinkTitlesGroup() {
  const [settings, setSettings] = useState<LinkTitles>();

  useEffect(() => {
    void konkikaiApi.linkTitles().then(
      (r) => setSettings(r),
      () => {},
    );
  }, []);

  const toggle = (enabled: boolean) => {
    if (!settings) return;
    setSettings({ ...settings, enabled });
    void konkikaiApi.setLinkTitles({ enabled }).then((r) => {
      if (r.ok) return;
      setSettings(settings);
      toast.error(r.error);
    });
  };

  const hint =
    "Shows the real titles of links in the playlist, and reads direct links on trusted domains by their file name. This computer contacts the site of each link, for titles and thumbnails through yt-dlp.";

  return (
    <>
      <ToggleRow
        label="Look up link titles"
        hint={settings?.available === false ? `${hint} yt-dlp was not found.` : hint}
        checked={settings?.enabled ?? true}
        disabled={!settings}
        onChange={toggle}
      />
      <SettingRow
        label="Link title hosts"
        hint="One host per line, subdomains included. Links on these hosts are matched to AniList only by hand."
        stacked
      >
        <CommitTextarea
          value={settings?.hosts}
          placeholder="youtube.com"
          save={async (hosts) => {
            const r = await konkikaiApi.setLinkTitles({ hosts });
            return r.ok ? { ok: true, value: r.hosts } : r;
          }}
        />
      </SettingRow>
    </>
  );
}
