import { useCallback, useRef, useState } from "react";
import { renameSectionMarker } from "@/lib/player/playlist-markers";
import type { MediaItem } from "@/lib/player/types";

const COLLAPSED_SECTIONS_KEY = "konkikai-collapsed-sections";

function loadCollapsedSections(): Set<string> {
  try {
    const raw = JSON.parse(localStorage.getItem(COLLAPSED_SECTIONS_KEY) ?? "[]");
    return new Set(Array.isArray(raw) ? raw.filter((v) => typeof v === "string") : []);
  } catch {
    return new Set();
  }
}

function saveCollapsedSections(lines: Set<string>) {
  try {
    localStorage.setItem(COLLAPSED_SECTIONS_KEY, JSON.stringify([...lines]));
  } catch {
    /* private mode / quota: collapse state just is not remembered */
  }
}

/** Marker lines of collapsed sections, remembered across reloads. */
export function useCollapsedSections(items: MediaItem[]) {
  const [collapsedSections, setCollapsedSections] = useState(loadCollapsedSections);
  /** Latest items for `toggleSection`, which stays stable for the memoized rows. */
  const itemsRef = useRef(items);
  itemsRef.current = items;
  const toggleSection = useCallback((index: number) => {
    const line = itemsRef.current[index]?.source;
    if (!line) return;
    setCollapsedSections((prev) => {
      const next = new Set(prev);
      if (!next.delete(line)) next.add(line);
      saveCollapsedSections(next);
      return next;
    });
  }, []);
  /** Keeps a renamed section collapsed, as the state is keyed by its marker line. */
  const renameCollapsedSection = useCallback((line: string, name: string) => {
    setCollapsedSections((prev) => {
      if (!prev.has(line)) return prev;
      const next = new Set(prev);
      next.delete(line);
      next.add(renameSectionMarker(line, name));
      saveCollapsedSections(next);
      return next;
    });
  }, []);

  return { collapsedSections, toggleSection, renameCollapsedSection };
}
