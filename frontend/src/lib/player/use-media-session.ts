import { useEffect, useRef } from "react";
import { usePlayerStore, getActiveTrack, getDisplayPosition } from "./store";

function isFirefox() {
  return typeof navigator !== "undefined" && /firefox/i.test(navigator.userAgent);
}

export function useMediaSession() {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const selectedPlayer = usePlayerStore((s) => s.selectedPlayer);
  const status = usePlayerStore((s) => s.players[s.selectedPlayer]?.status ?? "Stopped");
  const playlist = usePlayerStore((s) => s.playlist);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const players = usePlayerStore((s) => s.players);
  const ready = usePlayerStore((s) => s.mediaSessionReady);
  const enabled = usePlayerStore((s) => s.mediaSessionEnabled);
  const setReady = usePlayerStore((s) => s.setMediaSessionReady);

  const track = getActiveTrack({ selectedPlayer, playlist, currentIndex, players });

  // Silent audio + Media Session only while the user leaves the toggle on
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
      audio.play().catch(() => undefined);
    } else {
      audio.pause();
    }
  }, [enabled, ready, status]);

  useEffect(() => {
    if (!enabled || !("mediaSession" in navigator)) return;
    const store = usePlayerStore.getState();

    const artwork = track?.thumbnail
      ? [{ src: track.thumbnail, sizes: "512x512", type: "image/webp" as const }]
      : [];

    navigator.mediaSession.metadata = new MediaMetadata({
      title: track?.title ?? "PlayerCTL",
      artist: track?.artist || "PlayerCTL",
      album: track?.year ?? "Remote",
      artwork,
    });
    navigator.mediaSession.playbackState = status === "Playing" ? "playing" : "paused";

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

    const duration = track?.duration ?? 0;
    if (duration > 0) {
      try {
        navigator.mediaSession.setPositionState({
          duration,
          playbackRate: 1,
          position: Math.min(duration, getDisplayPosition(store)),
        });
      } catch {
        /* browsers may reject while paused */
      }
    }
  }, [enabled, track, status]);

  return audioRef;
}
