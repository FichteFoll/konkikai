/**
 * Manually marking a playlist row's episode as watched on AniList.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */
import { episodeNumberFromLabel } from "./anilist-tones.ts";

/** How an update to episode 1 treats an entry that already has progress; the backend's names. */
export type MarkWatchedChoice = "keep_dates" | "restart" | "rewatch";

export const MARK_WATCHED_CHOICE_LABEL: Record<MarkWatchedChoice, string> = {
  keep_dates: "Keep start date",
  restart: "Start over",
  rewatch: "Rewatch",
};

/** The fields of a playlist row's AniList info that decide whether it can be marked. */
export type MarkWatchedRowInfo = {
  matched: boolean;
  mediaId?: number;
  inList?: boolean;
  progress?: number | null;
  /** Total episodes on AniList, null when unknown. */
  episodes?: number | null;
  effectiveEpisode?: number;
};

export type MarkWatchedTarget = { mediaId: number; episode: number };

/** The AniList media and episode a row marks as watched, or null when there is nothing to mark. */
export function markWatchedTarget(
  info: MarkWatchedRowInfo | undefined,
  episodeLabel: string | null | undefined,
): MarkWatchedTarget | null {
  if (!info?.matched || typeof info.mediaId !== "number") return null;
  const episode = info.effectiveEpisode ?? episodeNumberFromLabel(episodeLabel);
  if (episode == null) return null;
  if (info.inList && info.progress === episode) return null;
  return { mediaId: info.mediaId, episode };
}

/**
 * Whether the episode after the AniList progress is the one after this row,
 * which "Add episode N+1" already adds.
 * False when the row's show, episode or list status is unknown.
 */
export function anilistNextFollowsRow(
  info: MarkWatchedRowInfo | undefined,
  episodeLabel: string | null | undefined,
): boolean {
  if (!info?.matched || info.inList == null) return false;
  const episode = info.effectiveEpisode ?? episodeNumberFromLabel(episodeLabel);
  if (episode == null) return false;
  const progress = info.inList ? (info.progress ?? 0) : 0;
  return progress === episode;
}

/**
 * The episode after the AniList progress of a row's show,
 * or null when the list status is unknown or the show is finished.
 */
export function anilistNextEpisode(info: MarkWatchedRowInfo | undefined): number | null {
  if (!info?.matched || info.inList == null) return null;
  const next = (info.inList ? (info.progress ?? 0) : 0) + 1;
  if (info.episodes != null && next > info.episodes) return null;
  return next;
}

/** Why the backend asks how to treat episode 1; progress 0 only asks for a completed show. */
export function markWatchedQuestion(progress: number): string {
  if (progress === 0) return "AniList lists this show as completed.";
  return `AniList progress is at episode ${progress}.`;
}

export function markWatchedErrorMessage(
  res: { error?: string; total?: number | null },
  episode: number,
): string {
  switch (res.error) {
    case "list_unavailable":
      return "AniList is unavailable, try again later";
    case "episode_beyond_total":
      return `Episode ${episode} is past the show's ${res.total} episodes`;
    case "choice_required":
      return "AniList progress changed meanwhile, try again";
    case "not_logged_in":
      return "Log in to AniList first";
    default:
      return `Could not mark episode ${episode} watched (${res.error ?? "no answer"})`;
  }
}
