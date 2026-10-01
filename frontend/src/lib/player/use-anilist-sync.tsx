import { useEffect, useRef, type ReactNode } from "react";
import { toast } from "sonner";
import { playerctlApi } from "@/lib/player/api";
import { usePlayerStore } from "@/lib/player/store";

const ANILIST_LOGIN_KEY = "pctl-anilist-logged-in";
const ANILIST_USER_KEY = "pctl-anilist-username";

/** Parse episode number from labels like "E12", "12", "Episode 12". */
export function parseEpisodeNumber(label: string | null | undefined): number | null {
  if (!label) return null;
  const m = String(label).match(/(?:^|[^\d])(?:E|EP|Episode\s*)?(\d{1,4})(?:\s*$|[^\d])/i)
    || String(label).match(/^(\d{1,4})$/);
  if (!m) return null;
  const n = parseInt(m[1]!, 10);
  return Number.isFinite(n) && n > 0 ? n : null;
}

export function seriesTitleForAnilist(item: {
  title: string;
  episodeLabel?: string | null;
  source: string;
}): string {
  // Prefer parsed series title. Keep S2+ for season matching; S1 is noise.
  let t = (item.title || "").trim();
  if (!t || t === "?") {
    const base = item.source.split(/[/\\]/).pop() || item.source;
    t = base.replace(/\.[^.]+$/, "");
  }
  // Only strip trailing S1 / S01 — never S2+
  t = t.replace(/\s+S0*1\s*$/i, "").trim();
  t = t.replace(/\s*[Ee]\d{1,4}\s*$/u, "").trim();
  return t;
}

type AnilistToastPayload = {
  message?: string;
  title?: string;
  episode?: number;
  coverImage?: string | null;
  mediaId?: number;
  completed?: boolean;
  needsScore?: boolean;
  status?: string;
};

/** Sequential toast queue — never drop backend updates; one at a time. */
const anilistToastQueue: AnilistToastPayload[] = [];
let anilistToastBusy = false;

function pumpAnilistToasts() {
  if (anilistToastBusy || anilistToastQueue.length === 0) return;
  anilistToastBusy = true;
  const payload = anilistToastQueue.shift()!;
  const text =
    payload.message ||
    (payload.title && payload.episode
      ? `AniList: ${payload.title} → ep ${payload.episode}`
      : payload.title
        ? `AniList: ${payload.title}`
        : "AniList updated");
  const icon: ReactNode | undefined = payload.coverImage
    ? (
        <img
          src={payload.coverImage}
          alt=""
          width={28}
          height={40}
          className="size-7 rounded-sm object-cover"
        />
      )
    : undefined;

  const done = () => {
    // Small gap so the next toast is readable even if dismiss is instant
    window.setTimeout(() => {
      anilistToastBusy = false;
      pumpAnilistToasts();
    }, 400);
  };

  const needsScore =
    Boolean(payload.needsScore || payload.completed) &&
    typeof payload.mediaId === "number";

  if (needsScore) {
    toast(text, {
      duration: 12_000,
      icon,
      description: "Tap Score to rate 1–10",
      action: {
        label: "Score",
        onClick: () => {
          const raw = window.prompt(
            `Score for ${payload.title || "this show"} (1–10, empty to skip)`,
            "",
          );
          if (raw == null) return;
          const n = Number(String(raw).trim().replace(",", "."));
          if (!Number.isFinite(n) || n < 1 || n > 10) {
            toast.error("Score must be 1–10");
            return;
          }
          void playerctlApi.anilistScore(payload.mediaId!, n).then(
            (res) => {
              if (res.ok) {
                const ui = res.scoreUi ?? n;
                const confirmedUi = res.scoreConfirmedUi ?? res.scoreConfirmed;
                toast.success(
                  confirmedUi != null
                    ? `Scored ${ui}/10 (AniList ${confirmedUi}/10)`
                    : `Scored ${ui}/10`,
                );
              } else toast.error(res.error || "Could not save score");
            },
            () => toast.error("Could not save score"),
          );
        },
      },
      onDismiss: done,
      onAutoClose: done,
    });
  } else {
    toast(text, {
      duration: 4500,
      icon,
      onDismiss: done,
      onAutoClose: done,
    });
  }
}

function showAnilistToast(payload: AnilistToastPayload) {
  anilistToastQueue.push(payload);
  pumpAnilistToasts();
}

/**
 * Tracks real playing time (not paused) and reports to the backend when the
 * AniList progress threshold is met. Also drains pending update toasts on
 * visibility / focus (mobile wake).
 */
export function useAnilistSync(loggedIn: boolean) {
  const accumMs = useRef(0);
  const lastTick = useRef<number | null>(null);
  const lastSource = useRef<string | null>(null);
  const reported = useRef(new Set<string>());
  const inflight = useRef(false);

  // Drain server-side toasts (e.g. updates while the tab was frozen)
  useEffect(() => {
    if (!loggedIn) return;

    const pull = () => {
      void playerctlApi.anilistToasts().then(
        (res) => {
          for (const t of res.toasts || []) {
            showAnilistToast(t);
          }
        },
        () => {},
      );
    };

    pull();
    const onVis = () => {
      if (document.visibilityState === "visible") pull();
    };
    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("focus", pull);
    const interval = window.setInterval(pull, 60_000);
    return () => {
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("focus", pull);
      window.clearInterval(interval);
    };
  }, [loggedIn]);

  // Accumulate play time while Playing
  useEffect(() => {
    if (!loggedIn) return;

    const tick = () => {
      const state = usePlayerStore.getState();
      const id = state.selectedPlayer;
      const runtime = state.players[id];
      if (!runtime) return;

      const track = state.playlist[state.currentIndex];
      const source = track?.source || runtime.title || "";
      if (!source) return;

      if (lastSource.current !== source) {
        lastSource.current = source;
        accumMs.current = 0;
        lastTick.current = null;
      }

      if (runtime.status === "Playing") {
        const now = Date.now();
        if (lastTick.current != null) {
          accumMs.current += Math.min(2000, now - lastTick.current);
        }
        lastTick.current = now;
      } else {
        lastTick.current = null;
      }

      const duration = runtime.duration || 0;
      const playedSec = accumMs.current / 1000;
      const threshold = duration > 0 ? Math.min(120, Math.max(1, duration)) : 120;
      if (playedSec < threshold - 0.25) return;

      const reportKey = `${source}::${track?.episodeLabel || ""}`;
      if (reported.current.has(reportKey) || inflight.current) return;

      const episode = parseEpisodeNumber(track?.episodeLabel);
      if (episode == null) return;

      const title = seriesTitleForAnilist(
        track || { title: runtime.title || source, source },
      );
      if (!title) return;

      inflight.current = true;
      reported.current.add(reportKey);
      void playerctlApi
        .anilistProgress({
          title,
          episode,
          source,
          playedSeconds: playedSec,
          duration,
        })
        .then((res) => {
          if (res.updated && res.toast) {
            showAnilistToast(res.toast);
          } else if (res.updated) {
            showAnilistToast({
              title: res.toast?.title || title,
              episode,
            });
          }
          // still drain in case backend queued it
          void playerctlApi.anilistToasts().then((r) => {
            for (const t of r.toasts || []) showAnilistToast(t);
          });
        })
        .catch(() => {
          reported.current.delete(reportKey);
        })
        .finally(() => {
          inflight.current = false;
        });
    };

    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [loggedIn]);
}

export function readAnilistLoggedIn(): boolean {
  try {
    return localStorage.getItem(ANILIST_LOGIN_KEY) === "1";
  } catch {
    return false;
  }
}

export function writeAnilistLoggedIn(v: boolean) {
  try {
    if (v) localStorage.setItem(ANILIST_LOGIN_KEY, "1");
    else localStorage.removeItem(ANILIST_LOGIN_KEY);
  } catch {
    /* ignore */
  }
}

export { ANILIST_LOGIN_KEY, ANILIST_USER_KEY };
