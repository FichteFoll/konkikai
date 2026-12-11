import { useEffect, useRef } from "react";
import { getActiveTrack, getDisplayPosition } from "./player-runtime";
import { usePlayerStore } from "./store";

export function isFirefox() {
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

function absoluteUrl(path: string): string {
  return new URL(path, window.location.origin).href;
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
 * Pattern mirrors the original web UI:
 *  - <audio loop> with near-silent (or quiet) file
 *  - mediaSession only "ready" after a successful audio.play()
 *  - play/pause action handlers drive the local audio element first
 *
 * Entirely optional: failures must never break the rest of the UI
 * (Firefox + strict content blockers often deny autoplay / media fetch).
 *
 * The audio element and the session live in a hidden same-origin iframe,
 * whose ref this returns. Mount it only while the setting is on.
 * Once a document has used the Media Session API, Firefox keeps offering its session
 * (e.g. over MPRIS) until the document goes away, even after the media is removed
 * and the metadata and action handlers are cleared;
 * removing the iframe is what ends it without a reload.
 */
export function useMediaSession() {
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const sessionRef = useRef<MediaSession | null>(null);
  const handlersBound = useRef(false);

  const status = usePlayerStore((s) => s.playback.status);
  const title = usePlayerStore((s) => getActiveTrack(s)?.title ?? "");
  const artist = usePlayerStore((s) => getActiveTrack(s)?.artist ?? "");
  const thumbnail = usePlayerStore((s) => s.playback.thumbnail);
  const ready = usePlayerStore((s) => s.mediaSessionReady);
  const setReady = usePlayerStore((s) => s.setMediaSessionReady);

  const bindActionHandlers = () => {
    const session = sessionRef.current;
    if (!session || handlersBound.current) return;
    handlersBound.current = true;

    try {
      session.setActionHandler("play", () => {
        const audio = audioRef.current;
        void (async () => {
          if (audio) {
            audio.loop = true;
            await safePlay(audio);
          }
          try {
            session.playbackState = "playing";
          } catch {
            /* ignore */
          }
          usePlayerStore.getState().play();
        })();
      });

      session.setActionHandler("pause", () => {
        safePause(audioRef.current);
        try {
          session.playbackState = "paused";
        } catch {
          /* ignore */
        }
        usePlayerStore.getState().pause();
      });

      session.setActionHandler("previoustrack", () => {
        usePlayerStore.getState().previous();
      });
      session.setActionHandler("nexttrack", () => {
        usePlayerStore.getState().next();
      });
      session.setActionHandler("seekbackward", () => {
        const s = usePlayerStore.getState();
        s.seekRelative(-s.skipSeconds);
      });
      session.setActionHandler("seekforward", () => {
        const s = usePlayerStore.getState();
        s.seekRelative(s.skipSeconds);
      });
      // Do NOT handle "seekto". On mobile (especially Firefox), the OS fires
      // seekto with seekTime=0 or a stale position when the phone sleeps /
      // the tab is frozen — that was rewinding real mpv playback. Absolute
      // seeks are only allowed from the on-screen seek bar (and chapter
      // seeks go through mpv chapter IPC, not seekAbsolute).
      try {
        session.setActionHandler("seekto", null);
      } catch {
        /* older engines may not allow clearing */
      }
    } catch {
      handlersBound.current = false;
    }
  };

  // Start the local audio and session; unmounting removes the iframe and ends both
  useEffect(() => {
    const frameWindow = frameRef.current?.contentWindow;
    if (!frameWindow) return;
    const audio = frameWindow.document.createElement("audio");
    frameWindow.document.body.append(audio);
    audioRef.current = audio;
    sessionRef.current =
      "mediaSession" in frameWindow.navigator ? frameWindow.navigator.mediaSession : null;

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
      audio.src = absoluteUrl(primary);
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
          audio.src = absoluteUrl("/audio/quiet_tone.mp3");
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
      safePause(audio);
      try {
        audio.removeAttribute("src");
        audio.load();
      } catch {
        /* ignore */
      }
      audio.remove();
      setReady(false);
      audioRef.current = null;
      sessionRef.current = null;
      handlersBound.current = false;
    };
  }, [setReady]);

  // Keep local audio in sync with remote player status
  useEffect(() => {
    const audio = audioRef.current;
    if (!audio || !ready) return;
    if (status === "Playing") {
      if (audio.paused) void safePlay(audio);
    } else {
      safePause(audio);
    }
  }, [ready, status]);

  // Metadata (sparse — identity changes only)
  useEffect(() => {
    const session = sessionRef.current;
    if (!ready || !session) return;

    try {
      session.metadata = new MediaMetadata({
        title: title || "konkikai",
        artist: artist || "Web Interface",
        album: "konkikai Remote",
        artwork: absoluteArtwork(thumbnail),
      });

      // Prefer paused over none so the session stays on the lock screen while stopped
      session.playbackState = status === "Playing" ? "playing" : "paused";
    } catch {
      /* privacy mode / unsupported */
    }

    bindActionHandlers();
  }, [ready, title, artist, thumbnail, status]);

  // Position state: the browser extrapolates from (position, playbackRate),
  // so it only needs a push when the clock anchor, status or duration change.
  // Subscribing outside React keeps this component from re-rendering on each re-anchor.
  useEffect(() => {
    const session = sessionRef.current;
    if (!ready || !session) return;

    const push = () => {
      const state = usePlayerStore.getState();
      const { duration } = state.playback;
      if (duration <= 0) return;
      try {
        session.setPositionState({
          duration,
          playbackRate: 1,
          position: Math.min(duration, Math.max(0, getDisplayPosition(state))),
        });
      } catch {
        /* ignore */
      }
    };

    push();
    return usePlayerStore.subscribe((state, prev) => {
      const a = state.playback;
      const b = prev.playback;
      if (
        a.basePosition === b.basePosition &&
        a.startedAt === b.startedAt &&
        a.position === b.position &&
        a.status === b.status &&
        a.duration === b.duration
      ) {
        return;
      }
      push();
    });
  }, [ready]);

  return frameRef;
}
