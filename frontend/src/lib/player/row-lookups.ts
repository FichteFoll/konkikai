import { toast } from "sonner";
import { konkikaiApi } from "@/lib/player/api";
import type { PathAdd } from "@/lib/player/playlist-edits";

/** Adds the episode after the one `source` has; true when one was added or moved. */
export async function addEpisodeAfter(opts: {
  source: string;
  onAddPath: (path: string) => PathAdd;
}): Promise<boolean> {
  const source = opts.source.trim();
  if (!source) return false;
  return addNextEpisodeFile(
    () => konkikaiApi.anilistNextEpisode(source, { afterRow: true }),
    opts.onAddPath,
  );
}

/** Adds the next episode after `username`'s AniList progress; true when one was added or moved. */
export async function addNextFromAnilistList(opts: {
  username: string;
  source: string;
  onAddPath: (path: string) => PathAdd;
}): Promise<boolean> {
  const source = opts.source.trim();
  const user = (opts.username || "").trim();
  if (!user || !source) return false;
  return addNextEpisodeFile(
    () => konkikaiApi.anilistNextEpisode(source, { username: user }),
    opts.onAddPath,
  );
}

async function addNextEpisodeFile(
  lookup: () => ReturnType<typeof konkikaiApi.anilistNextEpisode>,
  onAddPath: (path: string) => PathAdd,
): Promise<boolean> {
  try {
    const res = await lookup();
    if (res?.ok && res.name) {
      const added = onAddPath(res.name);
      if (added) {
        const verb = added === "moved" ? "Moved" : "Added";
        toast(res.episode != null ? `${verb} episode ${res.episode}` : `${verb} next episode`);
        return true;
      }
      toast.error(
        res.episode != null
          ? `Episode ${res.episode} is already in the playlist`
          : "Already in playlist",
      );
    } else {
      toast.error(res?.message || "Could not find next episode");
    }
  } catch (e) {
    toast.error(e instanceof Error ? e.message : "Next episode lookup failed");
  }
  return false;
}
