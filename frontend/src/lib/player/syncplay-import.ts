import { toast } from "sonner";
import { konkikaiApi } from "@/lib/player/api";

/** Dispatched on `window` after an import changed config.toml, with the imported server and room. */
export const SYNCPLAY_SETTINGS_IMPORTED = "konkikai-syncplay-import";

export type SyncplaySettingsImported = { server: string; room: string };

/** Merge Syncplay's settings into config.toml, announce the change and report it as a toast. */
export async function importSyncplaySettings(): Promise<void> {
  try {
    const r = await konkikaiApi.importSyncplay();
    if (!r.ok) {
      toast.error(r.error || "Import failed");
      return;
    }
    if (!r.imported?.length) {
      toast.success("syncplay.ini holds nothing to import.");
      return;
    }
    const detail: SyncplaySettingsImported = { server: r.server ?? "", room: r.room ?? "" };
    window.dispatchEvent(new CustomEvent(SYNCPLAY_SETTINGS_IMPORTED, { detail }));
    toast.success(
      "Imported the settings from Syncplay. The name applies now, the room on the next join, the mpv path on the next start.",
    );
  } catch {
    toast.error("Import failed");
  }
}
