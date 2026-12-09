import { useMediaSession } from "@/lib/player/use-media-session";

/**
 * Hidden looping `<audio>` element that keeps the lock-screen media session alive.
 * A component of its own because `useMediaSession` subscribes to playback status,
 * title, artist, duration and thumbnail, which would otherwise re-render `AppShell`.
 */
export function MediaSessionAudio() {
  const audioRef = useMediaSession();
  return <audio ref={audioRef} className="hidden" playsInline loop preload="auto" />;
}
