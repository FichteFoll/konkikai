import { useEffect, useState } from "react";
import { ConfirmDialog } from "@/components/player/confirm-dialog";
import { konkikaiApi } from "@/lib/player/api";
import { importSyncplaySettings } from "@/lib/player/syncplay-import";

/**
 * First-run offer to seed config.toml from syncplay.ini.
 * Declining is not remembered: the backend keeps asking until config.toml exists.
 */
export function SyncplayImportPrompt() {
  const [iniPath, setIniPath] = useState<string>();

  useEffect(() => {
    void konkikaiApi.syncplayImportStatus().then(
      (r) => {
        if (r.available && !r.configured) setIniPath(r.path ?? "syncplay.ini");
      },
      () => {},
    );
  }, []);

  if (iniPath === undefined) return null;
  return (
    <ConfirmDialog
      title="Import Syncplay settings?"
      message={`Seed konkikai from ${iniPath}: server, name, room, saved servers and rooms, trusted domains, media folders and the mpv path. Settings, Room offers this again later.`}
      confirmLabel="Import"
      destructive={false}
      onConfirm={() => void importSyncplaySettings()}
      onClose={() => setIniPath(undefined)}
    />
  );
}
