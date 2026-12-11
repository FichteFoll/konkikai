import { useMediaSession } from "@/lib/player/use-media-session";
import { usePlayerStore } from "@/lib/player/store";

/**
 * Hidden looping audio that keeps the lock-screen media session alive.
 * Only mounted while the setting is on, so that turning it off removes its iframe,
 * which is what makes browsers drop the session without a reload.
 */
export function MediaSessionAudio() {
  const enabled = usePlayerStore((s) => s.mediaSessionEnabled);
  return enabled ? <ActiveMediaSession /> : null;
}

/**
 * A component of its own because `useMediaSession` subscribes to playback status,
 * title, artist, duration and thumbnail, which would otherwise re-render `AppShell`.
 */
function ActiveMediaSession() {
  const frameRef = useMediaSession();
  return <iframe ref={frameRef} className="hidden" title="Media session" aria-hidden />;
}
