import { migrateLegacyStorage } from "@/lib/player/legacy-storage";

try {
  migrateLegacyStorage(window.localStorage);
} catch {
  // Accessing `window.localStorage` itself can throw (blocked storage).
}
