import { playerctlApi } from "./api";

/**
 * playerctl --list-all includes dormant Chromium MPRIS stubs that error on
 * `playerctl metadata`. Real tabs (YouTube, ARTE, …) succeed once media is active.
 * We only show players that currently answer metadata — re-probed on each refresh.
 */
export function pickSelectedPlayer(names: string[], current: string): string {
  if (names.includes(current)) return current;
  if (names.includes("mpv")) return "mpv";
  const mpvLike = names.find((n) => n === "mpv" || n.startsWith("mpv."));
  if (mpvLike) return mpvLike;
  if (names.length) return names[0]!;
  return current || "mpv";
}

export function looksLikeOurMediaSession(
  meta: {
    title?: string | null;
    artist?: string | null;
    album?: string | null;
  } | null,
): boolean {
  if (!meta) return false;
  const album = (meta.album || "").trim();
  if (album === "PlayerCTL Remote") return true;
  const title = (meta.title || "").trim();
  const artist = (meta.artist || "").trim();
  return title === "PlayerCTL" && (artist === "PlayerCTL" || artist === "");
}

/** true if combined /api/status succeeds (same 400 gate as old metadata). */
async function playerReachable(name: string): Promise<boolean> {
  try {
    const snap = await playerctlApi.status(name);
    if (!snap || typeof snap !== "object") return false;
    if (snap.error) return false;
    if (looksLikeOurMediaSession(snap)) return false;
    return true;
  } catch {
    return false;
  }
}

export async function filterReachablePlayers(names: string[]): Promise<string[]> {
  const flags = await Promise.all(names.map((n) => playerReachable(n)));
  return names.filter((_, i) => flags[i]);
}
