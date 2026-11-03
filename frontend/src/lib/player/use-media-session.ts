import { useEffect, useRef } from "react";
import { getActiveTrack, getDisplayPosition } from "./player-runtime";
import { usePlayerStore } from "./store";

function isFirefox() {
  return typeof navigator !== "undefined" && /firefox/i.test(navigator.userAgent);
}

/**
 * Prefer a tiny audible tone on engines that ignore pure digital silence
 * (Firefox always; also a safe default when silent.mp3 fails to "activate"
 * Media Session on some Chromium mobile builds).
 */
function pickAudioSrc(): string {
  return isFirefox() ? "/audio/quiet_tone.mp3" : "/audio/silent.mp3";
}

function absoluteArtwork(src: string | undefined): { src: string; sizes: string; type: string }[] {
  if (!src) return [];
  try {
    const abs =
      src.startsWith("http://") || src.startsWith("https://")
        ? src
        : new URL(src, window.location.origin).href;
    return [{ src: abs, sizes: "512x512", type: "image/webp" }];
  } catch {
    return [];
  }
}

/**
 * HTMLMediaElement.play() is specified to return a Promise, but privacy
 * extensions / older stubs sometimes return undefined or throw synchronously.
 * Never call .catch on the raw return value.
 */
function safePlay(audio: HTMLMediaElement): Promise<boolean> {
  try {
    const maybe: unknown = audio.play();
    if (
      maybe != null &&
      typeof maybe === "object" &&
      typeof (maybe as Promise<void>).then === "function"
    ) {
      return (maybe as Promise<void>).then(() => true).catch(() => false);
    }
    // Non-promise play(): treat as best-effort (may still be autoplay-blocked).
    return Promise.resolve(!audio.paused);
  } catch {
    return Promise.resolve(false);
  }
}

function safePause(audio: HTMLMediaElement | null | undefined) {
  try {
    audio?.pause();
  } catch {
    /* ignore */
  }
}

/**
 * Lock-screen / headset controls.
 * Pattern mirrors the classic PlayerCTL-Web UI:
 *  - <audio loop> with near-silent (or quiet) file
 *  - mediaSession only "ready" after a successful audio.play()
 *  - play/pause action handlers drive the local audio element first
 *
 * Entirely optional: failures must never break the rest of the UI
 * (Firefox + strict content blockers often deny autoplay / media fetch).
 */
export function useMediaSession() {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const handlersBound = useRef(false);

  const status = usePlayerStore((s) => s.players[s.selectedPlayer]?.status ?? "Stopped");
  const title = usePlayerStore((s) => {
    const t = getActiveTrack({
      selectedPlayer: s.selectedPlayer,
      playlist: s.playlist,
      currentIndex: s.currentIndex,
      players: s.players,
    });
    return t?.title ?? "";
  });
  const artist = usePlayerStore((s) => {
    const t = getActiveTrack({
      selectedPlayer: s.selectedPlayer,
      playlist: s.playlist,
      currentIndex: s.currentIndex,
      players: s.players,
    });
    return t?.artist ?? "";
  });
  const duration = usePlayerStore((s) => s.players[s.selectedPlayer]?.duration ?? 0);
  const thumbnail = usePlayerStore((s) => s.players[s.selectedPlayer]?.thumbnail);
  const ready = usePlayerStore((s) => s.mediaSessionReady);
  const enabled = usePlayerStore((s) => s.mediaSessionEnabled);
  const setReady = usePlayerStore((s) => s.setMediaSessionReady);

  const bindActionHandlers = () => {
    if (!("mediaSession" in navigator) || handlersBound.current) return;
    handlersBound.current = true;

    try {
      navigator.mediaSession.setActionHandler("play", () => {
        const audio = audioRef.current;
        void (async () => {
          if (audio) {
            audio.loop = true;
            await safePlay(audio);
          }
          try {
            navigator.mediaSession.playbackState = "playing";
          } catch {
            /* ignore */
          }
          usePlayerStore.getState().play();
        })();
      });

      navigator.mediaSession.setActionHandler("pause", () => {
        safePause(audioRef.current);
        try {
          navigator.mediaSession.playbackState = "paused";
        } catch {
          /* ignore */
        }
        usePlayerStore.getState().pause();
      });

      navigator.mediaSession.setActionHandler("previoustrack", () => {
        usePlayerStore.getState().previous();
      });
      navigator.mediaSession.setActionHandler("nexttrack", () => {
        usePlayerStore.getState().next();
      });
      navigator.mediaSession.setActionHandler("seekbackward", () => {
        const s = usePlayerStore.getState();
        s.seekRelative(-s.skipSeconds);
      });
      navigator.mediaSession.setActionHandler("seekforward", () => {
        const s = usePlayerStore.getState();
        s.seekRelative(s.skipSeconds);
      });
      // Do NOT handle "seekto". On mobile (especially Firefox), the OS fires
      // seekto with seekTime=0 or a stale position when the phone sleeps /
      // the tab is frozen — that was rewinding real mpv playback. Absolute
      // seeks are only allowed from the on-screen seek bar (and chapter
      // seeks go through mpv chapter IPC, not seekAbsolute).
      try {
        navigator.mediaSession.setActionHandler("seekto", null);
      } catch {
        /* older engines may not allow clearing */
      }
    } catch {
      handlersBound.current = false;
    }
  };

  // Enable / disable local audio + session
  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;

    if (!enabled) {
      safePause(audio);
      try {
        audio.removeAttribute("src");
        audio.load();
      } catch {
        /* ignore */
      }
      setReady(false);
      handlersBound.current = false;
      if ("mediaSession" in navigator) {
        try {
          navigator.mediaSession.metadata = null;
          navigator.mediaSession.playbackState = "none";
        } catch {
          /* ignore */
        }
      }
      return;
    }

    audio.loop = true;
    // iOS reads the attribute; HTMLAudioElement has no typed property for it.
    audio.setAttribute("playsinline", "");
    try {
      audio.volume = 0.001;
    } catch {
      /* ignore */
    }
    const primary = pickAudioSrc();
    try {
      audio.src = primary;
    } catch {
      setReady(false);
      return;
    }

    let cancelled = false;

    const tryEnable = async () => {
      if (cancelled) return false;
      const ok = await safePlay(audio);
      if (cancelled) return false;
      if (ok) {
        setReady(true);
        bindActionHandlers();
        return true;
      }
      // Pure silence sometimes fails to count as "media" on Chromium mobile —
      // fall back to the quiet tone used for Firefox.
      if (!primary.includes("quiet_tone")) {
        try {
          audio.src = "/audio/quiet_tone.mp3";
        } catch {
          setReady(false);
          return false;
        }
        const ok2 = await safePlay(audio);
        if (cancelled) return false;
        if (ok2) {
          setReady(true);
          bindActionHandlers();
          return true;
        }
      }
      setReady(false);
      return false;
    };

    void tryEnable();

    // Old UI used click; mobile needs touchend/pointerup as well
    const onInteract = () => {
      void tryEnable();
    };
    document.addEventListener("pointerup", onInteract, { once: true, passive: true });
    document.addEventListener("touchend", onInteract, { once: true, passive: true });
    document.addEventListener("click", onInteract, { once: true });

    return () => {
      cancelled = true;
      document.removeEventListener("pointerup", onInteract);
      document.removeEventListener("touchend", onInteract);
      document.removeEventListener("click", onInteract);
    };
  }, [enabled, setReady]);

  // Keep local audio in sync with remote player status
  useEffect(() => {
    const audio = audioRef.current;
    if (!audio || !enabled || !ready) return;
    if (status === "Playing") {
      if (audio.paused) void safePlay(audio);
    } else {
      safePause(audio);
    }
  }, [enabled, ready, status]);

  // Metadata (sparse — identity changes only)
  useEffect(() => {
    if (!enabled || !ready || !("mediaSession" in navigator)) return;

    try {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: title || "PlayerCTL",
        artist: artist || "Web Interface",
        album: "PlayerCTL Remote",
        artwork: absoluteArtwork(thumbnail),
      });

      // Prefer paused over none so the session stays on the lock screen while stopped
      navigator.mediaSession.playbackState =
        status === "Playing" ? "playing" : "paused";
    } catch {
      /* privacy mode / unsupported */
    }

    bindActionHandlers();
  }, [enabled, ready, title, artist, thumbnail, status]);

  // Position state (low frequency)
  useEffect(() => {
    if (!enabled || !ready || !("mediaSession" in navigator) || duration <= 0) return;

    const push = () => {
      try {
        const pos = getDisplayPosition(usePlayerStore.getState());
        navigator.mediaSession.setPositionState({
          duration,
          playbackRate: 1,
          position: Math.min(duration, Math.max(0, pos)),
        });
      } catch {
        /* ignore */
      }
    };

    push();
    if (status !== "Playing") return;
    const id = window.setInterval(push, 2000);
    return () => window.clearInterval(id);
  }, [enabled, ready, status, duration, title]);

  return audioRef;
}
