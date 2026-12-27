import { useMemo } from "react";
import { TrackSelects } from "@/components/player/track-selects";
import { getActiveTrack } from "@/lib/player/player-runtime";
import { usePlayerStore } from "@/lib/player/store";

/** The qualities and the video, audio and subtitle tracks of the current file. */
export function TracksTab() {
  const playback = usePlayerStore((s) => s.playback);
  const playlist = usePlayerStore((s) => s.playlist);
  const currentIndex = usePlayerStore((s) => s.currentIndex);
  const track = useMemo(
    () => getActiveTrack({ playlist, currentIndex, playback }),
    [playlist, currentIndex, playback],
  );
  return (
    <div className="p-3">
      <TrackSelects
        refreshKey={`${track?.source ?? ""}|${track?.title ?? ""}|${playback.status}`}
        fallback={<p className="text-sm text-muted-foreground">No tracks</p>}
      />
    </div>
  );
}
