import { toast } from "sonner";
import { konkikaiApi } from "@/lib/player/api";

/** Merge Syncplay's settings into config.toml and report the outcome as a toast. */
export async function importSyncplaySettings(): Promise<boolean> {
  try {
    const r = await konkikaiApi.importSyncplay();
    if (!r.ok) {
      toast.error(r.error || "Import failed");
      return false;
    }
    if (!r.imported?.length) {
      toast.success("syncplay.ini holds nothing to import.");
      return true;
    }
    toast.success(
      "Imported the settings from Syncplay. Room and name apply on the next join, the mpv path on the next start.",
    );
    return true;
  } catch {
    toast.error("Import failed");
    return false;
  }
}
