import { useEffect, useState } from "react";
import { CommitInput, SettingRow } from "@/components/player/settings/setting-controls";
import { konkikaiApi, type AppSettings } from "@/lib/player/api";
import { usePlayerStore } from "@/lib/player/store";

type PlaybackKey = "mpvPath" | "mpvArgs";

async function saveSetting(key: PlaybackKey, value: string) {
  const r = await konkikaiApi.setAppSettings({ [key]: value });
  return r.ok ? { ok: true as const, value: r[key] ?? value } : r;
}

/** How the host starts mpv; host only. */
export function PlaybackTab() {
  const isWindows = usePlayerStore((s) => s.hostPlatform === "win32");
  const [settings, setSettings] = useState<AppSettings>();

  useEffect(() => {
    void konkikaiApi.appSettings().then(
      (r) => setSettings(r ?? {}),
      () => {},
    );
  }, []);

  const value = (key: PlaybackKey) => (settings ? (settings[key] ?? "") : undefined);

  return (
    <>
      <SettingRow
        label="mpv binary"
        hint={
          isWindows
            ? "Full path, or a command on PATH. Empty uses mpv.exe next to konkikai.exe, then PATH. Restart required after change."
            : "Full path, or a command on PATH. Empty uses mpv on PATH. Restart required after change."
        }
      >
        <CommitInput
          value={value("mpvPath")}
          placeholder={isWindows ? "mpv.exe" : "mpv"}
          save={(v) => saveSetting("mpvPath", v)}
        />
      </SettingRow>
      <SettingRow
        label="mpv arguments"
        hint="Extra flags when starting mpv, such as a profile from your mpv.conf. Flags that konkikai needs itself are ignored. Restart required after change."
      >
        <CommitInput
          value={value("mpvArgs")}
          placeholder="--profile=anime"
          save={(v) => saveSetting("mpvArgs", v)}
        />
      </SettingRow>
    </>
  );
}
