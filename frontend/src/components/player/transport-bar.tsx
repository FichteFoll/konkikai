import { Transport } from "@/components/player/transport";
import { getActiveTrack } from "@/lib/player/player-runtime";
import { usePlayerStore } from "@/lib/player/store";

/** Transport fixed to the bottom of remote browser clients; desktop/local uses mpv. */
export function TransportBar() {
  const status = usePlayerStore((s) => s.playback.status);
  const hasTrack = usePlayerStore(
    (s) =>
      getActiveTrack({
        playlist: s.playlist,
        currentIndex: s.currentIndex,
        playback: s.playback,
      }) !== null,
  );
  const skipSeconds = usePlayerStore((s) => s.skipSeconds);
  const chapters = usePlayerStore((s) => s.chapters);
  const chapterIndex = usePlayerStore((s) => s.chapterIndex);
  const playPause = usePlayerStore((s) => s.playPause);
  const previous = usePlayerStore((s) => s.previous);
  const next = usePlayerStore((s) => s.next);
  const playlistPrevious = usePlayerStore((s) => s.playlistPrevious);
  const playlistNext = usePlayerStore((s) => s.playlistNext);
  const seekRelative = usePlayerStore((s) => s.seekRelative);

  const hasPreviousChapter = chapters.length > 0 && (chapterIndex == null || chapterIndex > 0);
  const hasNextChapter =
    chapters.length > 0 && (chapterIndex == null || chapterIndex < chapters.length - 1);

  return (
    <div
      data-transport-bar
      className="fixed inset-x-0 bottom-0 z-50 border-t border-border bg-background pb-safe"
      style={{ transform: "translateZ(0)" }}
    >
      <div className="flex w-full justify-center px-4 py-2.5">
        <Transport
          status={status}
          skipSeconds={skipSeconds}
          disabled={!hasTrack}
          previousLabel={hasPreviousChapter ? "Previous chapter" : "Previous playlist item"}
          nextLabel={hasNextChapter ? "Next chapter" : "Next playlist item"}
          onPlayPause={playPause}
          onPrevious={previous}
          onNext={next}
          onPlaylistPrevious={playlistPrevious}
          onPlaylistNext={playlistNext}
          onSkipBack={() => seekRelative(-skipSeconds)}
          onSkipForward={() => seekRelative(skipSeconds)}
        />
      </div>
    </div>
  );
}
