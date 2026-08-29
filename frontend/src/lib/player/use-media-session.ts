import { useEffect, useRef } from "react";
import { usePlayerStore, getActiveTrack, getDisplayPosition } from "./store";

function isFirefox() {
  return typeof navigator !== "undefined" && /firefox/i.test(navigator.userAgent);
}

/**
 * Lock-screen / headset controls via a near-silent looping audio element.
 * Keep updates sparse — MediaMetadata + setPositionState are expensive in Chromium.
 */
export function useMediaSession() {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const selectedPlayer = usePlayerStore((s) => s.selectedPlayer);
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

  // Silent audio lifecycle
  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;

    if (!enabled) {
      audio.pause();
      audio.removeAttribute("src");
      audio.load();
      setReady(false);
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

    audio.volume = 0.001;
    audio.loop = true;
    // Prefer fully silent asset; quiet_tone is a fallback for Firefox autoplay rules
    audio.src = isFirefox() ? "/audio/quiet_tone.mp3" : "/audio/silent.mp3";

    const enable = async () => {
      try {
        await audio.play();
        setReady(true);
      } catch {
        setReady(false);
      }
    };

    void enable();
    const onInteract = () => {
      void enable();
    };
    document.addEventListener("pointerdown", onInteract, { once: true });
    return () => document.removeEventListener("pointerdown", onInteract);
  }, [enabled, setReady]);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio || !enabled || !ready) return;
    if (status === "Playing") {
      if (audio.paused) void audio.play().catch(() => undefined);
    } else if (!audio.paused) {
      audio.pause();
    }
  }, [enabled, ready, status]);

  // Metadata + action handlers only when identity changes (not every position tick)
  useEffect(() => {
    if (!enabled || !("mediaSession" in navigator)) return;
    const store = usePlayerStore.getState();

    const artwork = thumbnail
      ? [{ src: thumbnail, sizes: "512x512", type: "image/webp" as const }]
      : [];

    navigator.mediaSession.metadata = new MediaMetadata({
      title: title || "PlayerCTL",
      artist: artist || "PlayerCTL",
      // Unique marker so we can hide *this* MPRIS instance without hiding other browser tabs
      album: "PlayerCTL Remote",
      artwork,
    });
    navigator.mediaSession.playbackState =
      status === "Playing" ? "playing" : status === "Paused" ? "paused" : "none";

    navigator.mediaSession.setActionHandler("play", () => store.play());
    navigator.mediaSession.setActionHandler("pause", () => store.pause());
    navigator.mediaSession.setActionHandler("previoustrack", () => store.previous());
    navigator.mediaSession.setActionHandler("nexttrack", () => store.next());
    navigator.mediaSession.setActionHandler("seekbackward", () =>
      store.seekRelative(-store.skipSeconds),
    );
    navigator.mediaSession.setActionHandler("seekforward", () =>
      store.seekRelative(store.skipSeconds),
    );
    navigator.mediaSession.setActionHandler("seekto", (details) => {
      if (typeof details.seekTime === "number") store.seekAbsolute(details.seekTime);
    });
  }, [enabled, title, artist, thumbnail, status]);

  // Position state at low frequency only
  useEffect(() => {
    if (!enabled || !("mediaSession" in navigator) || duration <= 0) return;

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
  }, [enabled, status, duration, title]);

  return audioRef;
}
