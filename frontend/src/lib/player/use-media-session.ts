import { useEffect, useRef } from "react";
import { usePlayerStore, getActiveTrack, getDisplayPosition } from "./store";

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
 * Lock-screen / headset controls.
 * Pattern mirrors the classic PlayerCTL-Web UI:
 *  - <audio loop> with near-silent (or quiet) file
 *  - mediaSession only "ready" after a successful audio.play()
 *  - play/pause action handlers drive the local audio element first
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

    navigator.mediaSession.setActionHandler("play", async () => {
      const audio = audioRef.current;
      try {
        if (audio) {
          audio.loop = true;
          await audio.play();
        }
        navigator.mediaSession.playbackState = "playing";
        usePlayerStore.getState().play();
      } catch (e) {
        console.error("[media-session] play failed", e);
      }
    });

    navigator.mediaSession.setActionHandler("pause", () => {
      const audio = audioRef.current;
      audio?.pause();
      navigator.mediaSession.playbackState = "paused";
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
    navigator.mediaSession.setActionHandler("seekto", (details) => {
      if (typeof details.seekTime === "number") {
        usePlayerStore.getState().seekAbsolute(details.seekTime);
      }
    });
  };

  // Enable / disable local audio + session
  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;

    if (!enabled) {
      audio.pause();
      audio.removeAttribute("src");
      audio.load();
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
    audio.playsInline = true;
    audio.volume = 0.001;
    const primary = pickAudioSrc();
    audio.src = primary;

    const tryEnable = async () => {
      try {
        await audio.play();
        setReady(true);
        bindActionHandlers();
        return true;
      } catch {
        // Pure silence sometimes fails to count as "media" on Chromium mobile —
        // fall back to the quiet tone used for Firefox.
        if (!primary.includes("quiet_tone")) {
          try {
            audio.src = "/audio/quiet_tone.mp3";
            await audio.play();
            setReady(true);
            bindActionHandlers();
            return true;
          } catch {
            /* still blocked */
          }
        }
        setReady(false);
        return false;
      }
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
      if (audio.paused) void audio.play().catch(() => undefined);
    } else if (!audio.paused) {
      audio.pause();
    }
  }, [enabled, ready, status]);

  // Metadata (sparse — identity changes only)
  useEffect(() => {
    if (!enabled || !ready || !("mediaSession" in navigator)) return;

    navigator.mediaSession.metadata = new MediaMetadata({
      title: title || "PlayerCTL",
      artist: artist || "Web Interface",
      album: "PlayerCTL Remote",
      artwork: absoluteArtwork(thumbnail),
    });

    // Prefer paused over none so the session stays on the lock screen while stopped
    navigator.mediaSession.playbackState =
      status === "Playing" ? "playing" : "paused";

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
