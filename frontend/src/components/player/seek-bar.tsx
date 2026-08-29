import { useEffect, useRef, useState } from "react";
import { usePlayerStore, getDisplayPosition } from "@/lib/player/store";
import { formatTime } from "@/lib/player/format";
import { cn } from "@/lib/utils";

/**
 * Local position interpolation — isolated from AppShell so the playlist
 * does not re-render with the playhead.
 */
export function SeekBar({
  duration,
  onSeek,
  showRemaining,
  onToggleRemaining,
}: {
  duration: number;
  onSeek: (seconds: number) => void;
  showRemaining: boolean;
  onToggleRemaining: () => void;
}) {
  const status = usePlayerStore((s) => s.players[s.selectedPlayer]?.status ?? "Stopped");
  const base = usePlayerStore((s) => s.players[s.selectedPlayer]?.basePosition ?? 0);
  const startedAt = usePlayerStore((s) => s.players[s.selectedPlayer]?.startedAt);

  const [pos, setPos] = useState(() => getDisplayPosition(usePlayerStore.getState()));
  /** While the user is dragging the thumb, show local value — ignore server/clock. */
  const [scrub, setScrub] = useState<number | null>(null);
  const scrubbing = scrub !== null;
  const seekTimer = useRef<number | null>(null);

  // ~10 Hz while playing; pause when scrubbing so the thumb doesn't fight the user
  useEffect(() => {
    setPos(getDisplayPosition(usePlayerStore.getState()));
    if (status !== "Playing" || scrubbing) return;
    const id = window.setInterval(() => {
      setPos(getDisplayPosition(usePlayerStore.getState()));
    }, 100);
    return () => window.clearInterval(id);
  }, [status, scrubbing, base, startedAt]);

  const dur = duration > 0 ? duration : 0;
  const display = scrubbing ? scrub! : pos;
  const remaining = Math.max(0, dur - display);

  const commitSeek = (seconds: number) => {
    onSeek(seconds);
  };

  const onScrub = (seconds: number) => {
    setScrub(seconds);
    // Light-throttle live seeks while dragging (feels responsive, limits API spam)
    if (seekTimer.current != null) window.clearTimeout(seekTimer.current);
    seekTimer.current = window.setTimeout(() => commitSeek(seconds), 80);
  };

  const onScrubEnd = (seconds: number) => {
    if (seekTimer.current != null) {
      window.clearTimeout(seekTimer.current);
      seekTimer.current = null;
    }
    setScrub(null);
    setPos(seconds);
    commitSeek(seconds);
  };

  return (
    <div className="flex flex-col gap-1.5">
      <input
        type="range"
        min={0}
        max={dur > 0 ? dur : 1}
        step={0.1}
        value={dur > 0 ? Math.min(display, dur) : 0}
        disabled={dur <= 0}
        onPointerDown={() => setScrub(display)}
        onPointerUp={(e) => onScrubEnd(Number((e.target as HTMLInputElement).value))}
        onPointerCancel={() => setScrub(null)}
        onChange={(e) => onScrub(Number(e.target.value))}
        className="w-full accent-[var(--playing)]"
        aria-label="Seek"
      />
      <div className="flex justify-between text-xs tabular-nums text-muted-foreground">
        <span>{formatTime(display)}</span>
        <button
          type="button"
          className={cn("hover:text-foreground", !dur && "opacity-50")}
          onClick={onToggleRemaining}
          disabled={!dur}
        >
          {showRemaining ? `−${formatTime(remaining)}` : formatTime(dur)}
        </button>
      </div>
    </div>
  );
}
