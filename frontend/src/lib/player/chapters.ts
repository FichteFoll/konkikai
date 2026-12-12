import type { MpvChapter } from "./api";

export type Chapter = { index: number; time: number; title?: string | null };

/** The chapter's title as is, or its one-based number when the title is blank. */
export function chapterLabel(chapter: Chapter): string {
  return chapter.title && chapter.title.trim() ? chapter.title : `Chapter ${chapter.index + 1}`;
}

/** Index of the chapter that contains `position` (last chapter with time <= pos). */
export function chapterIndexAt(position: number, chapters: readonly Chapter[]): number {
  if (chapters.length === 0) return 0;
  let idx = 0;
  for (let i = 0; i < chapters.length; i++) {
    if (position + 0.05 >= chapters[i]!.time) idx = i;
    else break;
  }
  return idx;
}

/** Chapters with a usable start time, numbered by position when the server sends no index. */
export function parseChapters(raw: readonly Partial<MpvChapter>[]): Chapter[] {
  return raw
    .filter((c) => c && typeof c.time === "number" && Number.isFinite(c.time) && c.time >= 0)
    .map((c, i) => ({
      index: typeof c.index === "number" ? c.index : i,
      time: Number(c.time),
      title: c.title ?? null,
    }));
}

/** The chapter reported by mpv, or else the one containing `position`. */
export function currentChapterIndex(
  reported: number | null | undefined,
  chapters: readonly Chapter[],
  position: number,
): number | null {
  if (typeof reported === "number" && reported >= 0) return reported;
  return chapters.length ? chapterIndexAt(position, chapters) : null;
}

/** The chapter `delta` steps away from the current one, or null past either end or without chapters. */
export function chapterStepTarget(
  chapters: readonly Chapter[],
  reported: number | null | undefined,
  position: number,
  delta: 1 | -1,
): Chapter | null {
  const current = currentChapterIndex(reported, chapters, position);
  if (current == null) return null;
  return chapters[current + delta] ?? null;
}
