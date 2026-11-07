import { useEffect, type ReactNode } from "react";
import { toast } from "sonner";
import { playerctlApi } from "@/lib/player/api";
import { showSystemNotification } from "@/lib/player/system-notifications";

const ANILIST_LOGIN_KEY = "pctl-anilist-logged-in";
const ANILIST_USER_KEY = "pctl-anilist-username";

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
  const icon: ReactNode | undefined = payload.coverImage ? (
    <img
      src={payload.coverImage}
      alt=""
      width={28}
      height={40}
      className="size-7 rounded-sm object-cover"
    />
  ) : undefined;

  const done = () => {
    // Small gap so the next toast is readable even if dismiss is instant
    window.setTimeout(() => {
      anilistToastBusy = false;
      pumpAnilistToasts();
    }, 400);
  };

  const needsScore =
    Boolean(payload.needsScore || payload.completed) && typeof payload.mediaId === "number";

  if (needsScore) {
    const scoreToastMs = 120_000; // 2 minutes — user may need time to pick a score
    console.debug("[anilist] score toast shown", {
      title: payload.title,
      mediaId: payload.mediaId,
      episode: payload.episode,
      durationMs: scoreToastMs,
    });
    toast(text, {
      duration: scoreToastMs,
      icon,
      description: "Tap Score to rate 1–10",
      action: {
        label: "Score",
        onClick: () => {
          console.debug("[anilist] score toast action clicked", {
            title: payload.title,
            mediaId: payload.mediaId,
          });
          const raw = window.prompt(
            `Score for ${payload.title || "this show"} (1–10, empty to skip)`,
            "",
          );
          if (raw == null) {
            console.debug("[anilist] score prompt cancelled", {
              title: payload.title,
              mediaId: payload.mediaId,
            });
            return;
          }
          if (!String(raw).trim()) {
            console.debug("[anilist] score prompt skipped (empty)", {
              title: payload.title,
              mediaId: payload.mediaId,
            });
            return;
          }
          const n = Number(String(raw).trim().replace(",", "."));
          if (!Number.isFinite(n) || n < 1 || n > 10) {
            toast.error("Score must be 1–10");
            console.debug("[anilist] score prompt invalid", { raw, title: payload.title });
            return;
          }
          console.debug("[anilist] score submit", {
            title: payload.title,
            mediaId: payload.mediaId,
            score: n,
          });
          void playerctlApi.anilistScore(payload.mediaId!, n).then(
            (res) => {
              if (res.ok) {
                const ui = res.scoreUi ?? n;
                console.debug("[anilist] score saved", {
                  title: payload.title,
                  mediaId: payload.mediaId,
                  scoreUi: ui,
                  scoreConfirmed: res.scoreConfirmed,
                });
                toast.success(`Scored ${ui}/10`);
              } else {
                console.debug("[anilist] score save failed", {
                  title: payload.title,
                  error: res.error,
                });
                toast.error(res.error || "Could not save score");
              }
            },
            (err) => {
              console.debug("[anilist] score save error", err);
              toast.error("Could not save score");
            },
          );
        },
      },
      onDismiss: () => {
        console.debug("[anilist] score toast dismissed", {
          title: payload.title,
          mediaId: payload.mediaId,
        });
        done();
      },
      onAutoClose: () => {
        console.debug("[anilist] score toast auto-closed (timeout)", {
          title: payload.title,
          mediaId: payload.mediaId,
          durationMs: scoreToastMs,
        });
        done();
      },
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

function notifyAnilistUpdate(payload: AnilistToastPayload) {
  // A visible page shows the toast; the notification is for a backgrounded tab.
  if (document.visibilityState === "visible") return;
  const body = payload.episode
    ? payload.completed
      ? `Completed with episode ${payload.episode}`
      : `Progress set to episode ${payload.episode}`
    : payload.message || "Updated";
  void showSystemNotification(payload.title || "AniList", {
    body,
    icon: payload.coverImage ?? undefined,
    tag: payload.mediaId != null ? `anilist-${payload.mediaId}` : undefined,
  }).catch((err) => console.debug("[anilist] system notification failed", err));
}

function showAnilistToast(payload: AnilistToastPayload) {
  notifyAnilistUpdate(payload);
  // Drive playlist episode colors immediately; do not wait for the next match pass.
  if (typeof payload.mediaId === "number") {
    window.dispatchEvent(
      new CustomEvent("pctl-anilist-progress", {
        detail: {
          mediaId: payload.mediaId,
          episode: payload.episode,
          status: payload.status,
        },
      }),
    );
  }
  anilistToastQueue.push(payload);
  pumpAnilistToasts();
}

/**
 * Drains pending server-side AniList update toasts on load, on a timer and on
 * visibility / focus (mobile wake). Progress itself is reported by the server.
 */
export function useAnilistSync(loggedIn: boolean) {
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
