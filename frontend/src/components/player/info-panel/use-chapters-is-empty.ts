import { usePlayerStore } from "@/lib/player/store";

/** Whether the current file has no chapters. */
export function useChaptersIsEmpty(): boolean {
  return usePlayerStore((s) => s.chapters.length === 0);
}
