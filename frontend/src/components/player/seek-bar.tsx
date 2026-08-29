import { useEffect, useState } from "react";
import { usePlayerStore, getDisplayPosition } from "@/lib/player/store";
import { formatTime } from "@/lib/player/format";
import { cn } from "@/lib/utils";

/**
 * Local position interpolation. Keeping the clock here (not in AppShell)
 * avoids re-rendering the playlist / menus 4× per second.
 */
export function SeekBar({
  duration,
  onSeek,
  showRemaining,
  onToggleRemaining,
}: {
  /** Server duration; 0 if unknown */
  duration: number;
  onSeek: (seconds: number) => void;
  showRemaining: boolean;
  onToggleRemaining: () => void;
}) {
  const status = usePlayerStore((s) => s.players[s.selectedPlayer]?.status ?? "Stopped");
  const [pos, setPos] = useState(() => getDisplayPosition(usePlayerStore.getState()));

  useEffect(() => {
    setPos(getDisplayPosition(usePlayerStore.getState()));
    if (status !== "Playing") return;
    // 2 Hz is enough for a progress bar; smoother than poll, cheaper than rAF
    const id = window.setInterval(() => {
      setPos(getDisplayPosition(usePlayerStore.getState()));
    }, 500);
    return () => window.clearInterval(id);
  }, [status]);

  // Snap when store base position jumps (seek / poll)
  const base = usePlayerStore((s) => s.players[s.selectedPlayer]?.basePosition ?? 0);
  const startedAt = usePlayerStore((s) => s.players[s.selectedPlayer]?.startedAt);
  useEffect(() => {
    setPos(getDisplayPosition(usePlayerStore.getState()));
  }, [base, startedAt, status]);

  const dur = duration > 0 ? duration : 0;
  const pct = dur > 0 ? Math.min(100, (pos / dur) * 100) : 0;
  const remaining = Math.max(0, dur - pos);

  return (
    <div className="flex flex-col gap-1.5">
      <input
        type="range"
        min={0}
        max={dur > 0 ? dur : 1}
        step={0.1}
        value={dur > 0 ? Math.min(pos, dur) : 0}
        disabled={dur <= 0}
        onChange={(e) => onSeek(Number(e.target.value))}
        className="w-full accent-[var(--playing)]"
        aria-label="Seek"
      />
      <div className="flex justify-between text-xs tabular-nums text-muted-foreground">
        <span>{formatTime(pos)}</span>
        <button
          type="button"
          className={cn("hover:text-foreground", !dur && "opacity-50")}
          onClick={onToggleRemaining}
          disabled={!dur}
        >
          {showRemaining ? `−${formatTime(remaining)}` : formatTime(dur)}
        </button>
      </div>
      {/* pct reserved for future fill styling */}
      <span className="sr-only">{pct.toFixed(0)}%</span>
    </div>
  );
}
