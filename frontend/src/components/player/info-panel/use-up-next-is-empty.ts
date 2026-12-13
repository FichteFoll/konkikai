import { usePlayerStore } from "@/lib/player/store";
import { upNext } from "@/lib/player/up-next";

/** Whether no item follows the current one before playback stops. */
export function useUpNextIsEmpty(): boolean {
  return usePlayerStore((s) => {
    // An untrusted next item is still listed, so the backend's verdict is not needed here.
    const next = upNext(s.playlistPaths, s.currentIndex, () => false);
    return next === null || next.indices.length === 0;
  });
}
