import { toast } from "sonner";
import { konkikaiApi } from "@/lib/player/api";
import { lookupQueryFromFilename } from "@/lib/player/lookup-query";
import { openExternal, openExternalSync } from "@/lib/player/open-external";
import type { PathAdd } from "@/lib/player/playlist-edits";

/** Opens the matched AniList page, or resolves the playlist `source` first. */
export async function openAnilistPage(opts: {
  mediaId?: number | null;
  source: string;
}): Promise<void> {
  // Prefer the matched (relations-redirected) id so multi-cour shows open
  // the right season, not a title search that lands on season 1.
  // Known-id path stays fully synchronous for normal browser tabs so popup
  // blockers allow the window; app-mode is dispatched without await.
  if (typeof opts.mediaId === "number" && opts.mediaId > 0) {
    openExternalSync(`https://anilist.co/anime/${opts.mediaId}/`);
    return;
  }
  const source = opts.source.trim();
  if (!source) return;
  try {
    const res = await konkikaiApi.anilistResolve(source);
    if (res?.url) {
      await openExternal(res.url);
    } else {
      toast.error("Could not open AniList");
    }
  } catch {
    const fallback = `https://anilist.co/search/anime?search=${encodeURIComponent(lookupQueryFromFilename(source))}`;
    await openExternal(fallback);
  }
}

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
