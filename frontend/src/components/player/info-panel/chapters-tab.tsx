import { useEffect, useRef } from "react";
import { cn } from "@/lib/utils";
import { chapterLabel, currentChapterIndex } from "@/lib/player/chapters";
import { formatTime } from "@/lib/player/format";
import { getDisplayPosition } from "@/lib/player/player-runtime";
import { usePlayerStore } from "@/lib/player/store";
import { useClock } from "@/lib/player/use-clock";

/**
 * The current file's chapters. With `scrollToCurrent`, the current chapter is scrolled
 * into view once; the narrow page and the wide remote column leave it off,
 * since there it would scroll the page (only the host UI fills the height).
 */
export function ChaptersTab({ scrollToCurrent }: { scrollToCurrent: boolean }) {
  const chapters = usePlayerStore((s) => s.chapters);
  const reported = usePlayerStore((s) => s.chapterIndex);
  const status = usePlayerStore((s) => s.playback.status);
  const seekChapter = usePlayerStore((s) => s.seekChapter);

  const now = useClock(status === "Playing", 1000);
  const current = currentChapterIndex(
    reported,
    chapters,
    getDisplayPosition(usePlayerStore.getState(), now),
  );

  const currentRow = useRef<HTMLButtonElement | null>(null);
  const scrolled = useRef(false);
  useEffect(() => {
    if (!scrollToCurrent || scrolled.current || chapters.length === 0) return;
    scrolled.current = true;
    currentRow.current?.scrollIntoView({ block: "nearest" });
  }, [chapters.length, scrollToCurrent]);

  if (chapters.length === 0) {
    return <p className="p-3 text-sm text-muted-foreground">This file has no chapters</p>;
  }

  return (
    <ul className="flex flex-col">
      {chapters.map((c) => {
        const isCurrent = c.index === current;
        return (
          <li key={`${c.index}-${c.time}`}>
            <button
              type="button"
              ref={isCurrent ? currentRow : undefined}
              aria-current={isCurrent ? "true" : undefined}
              onClick={() => seekChapter(c.index)}
              className={cn(
                "flex h-[34px] w-full items-center justify-between gap-3 border-b border-border px-2.5 text-left text-sm hover:bg-secondary",
                isCurrent && "bg-current-row font-bold",
              )}
            >
              <span className="min-w-0 truncate">{chapterLabel(c)}</span>
              <span className="shrink-0 font-mono text-xs text-muted-foreground">{formatTime(c.time)}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
