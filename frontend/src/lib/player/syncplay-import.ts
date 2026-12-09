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
    const count = r.imported?.length ?? 0;
    if (count === 0) {
      toast.success("syncplay.ini holds nothing to import.");
    } else {
      toast.success(
        `Imported ${count} settings from Syncplay. Room and name apply on the next join, the mpv path on the next start.`,
      );
    }
    return true;
  } catch {
    toast.error("Import failed");
    return false;
  }
}
