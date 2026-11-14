import { toast } from "sonner";
import { playerctlApi } from "@/lib/player/api";
import type { PathAdd } from "@/lib/player/playlist-edits";

function lookupQuery(query: string): string | null {
  const q = (query || "").trim();
  if (!q || q === "…" || q === "?") return null;
  return q;
}

/** Opens the matched AniList page, or resolves `query` first. */
export async function openAnilistPage(opts: {
  mediaId?: number | null;
  query: string;
}): Promise<void> {
  // Prefer the matched (relations-redirected) id so multi-cour shows open
  // the right season, not a title search that lands on season 1.
  // Must stay synchronous (no await before it) so popup blockers allow the window.
  if (typeof opts.mediaId === "number" && opts.mediaId > 0) {
    window.open(`https://anilist.co/anime/${opts.mediaId}/`, "_blank", "noopener,noreferrer");
    return;
  }
  const q = lookupQuery(opts.query);
  if (!q) return;
  try {
    const res = await playerctlApi.anilistResolve(q);
    if (res?.url) {
      window.open(res.url, "_blank", "noopener,noreferrer");
    } else {
      toast.error("Could not open AniList");
    }
  } catch {
    const fallback = `https://anilist.co/search/anime?search=${encodeURIComponent(q)}`;
    window.open(fallback, "_blank", "noopener,noreferrer");
  }
}

/** Adds the episode after `episode` of the show; true when one was added or moved. */
export async function addEpisodeAfter(opts: {
  query: string;
  episode: number;
  onAddPath: (path: string) => PathAdd;
}): Promise<boolean> {
  const q = lookupQuery(opts.query);
  if (!q) return false;
  return addNextEpisodeFile(
    () => playerctlApi.anilistNextEpisode(q, { afterEpisode: opts.episode }),
    opts.onAddPath,
  );
}

/** Adds the next episode after `username`'s AniList progress; true when one was added or moved. */
export async function addNextFromAnilistList(opts: {
  username: string;
  query: string;
  onAddPath: (path: string) => PathAdd;
}): Promise<boolean> {
  const q = lookupQuery(opts.query);
  const user = (opts.username || "").trim();
  if (!user || !q) return false;
  return addNextEpisodeFile(
    () => playerctlApi.anilistNextEpisode(q, { username: user }),
    opts.onAddPath,
  );
}

async function addNextEpisodeFile(
  lookup: () => ReturnType<typeof playerctlApi.anilistNextEpisode>,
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
