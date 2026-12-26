import { useCallback, useMemo, useRef, useState } from "react";
import { renameSectionMarker } from "@/lib/player/playlist-markers";
import type { MediaItem } from "@/lib/player/types";

const COLLAPSED_SECTIONS_KEY = "konkikai-collapsed-sections";
/** Sections that are collapsed by default but were expanded. */
const EXPANDED_SECTIONS_KEY = "konkikai-expanded-sections";

function loadLines(key: string): Set<string> {
  try {
    const raw = JSON.parse(localStorage.getItem(key) ?? "[]");
    return new Set(Array.isArray(raw) ? raw.filter((v) => typeof v === "string") : []);
  } catch {
    return new Set();
  }
}

function saveLines(key: string, lines: Set<string>) {
  try {
    localStorage.setItem(key, JSON.stringify([...lines]));
  } catch {
    /* private mode / quota: collapse state just is not remembered */
  }
}

const loadCollapsedSections = () => loadLines(COLLAPSED_SECTIONS_KEY);
const loadExpandedSections = () => loadLines(EXPANDED_SECTIONS_KEY);

/** Adds `line` to `lines` or removes it, and stores the result under `key`. */
function toggledLines(key: string, lines: Set<string>, line: string): Set<string> {
  const next = new Set(lines);
  if (!next.delete(line)) next.add(line);
  saveLines(key, next);
  return next;
}

/** `lines` with `line` renamed to `name`, stored under `key`; the same set without `line`. */
function renamedLines(key: string, lines: Set<string>, line: string, name: string): Set<string> {
  if (!lines.has(line)) return lines;
  const next = new Set(lines);
  next.delete(line);
  next.add(renameSectionMarker(line, name));
  saveLines(key, next);
  return next;
}

/**
 * Marker lines of collapsed sections, remembered across reloads.
 * `defaultCollapsed` names the marker lines whose sections start collapsed;
 * expanding one of them is remembered as well.
 */
export function useCollapsedSections(
  items: MediaItem[],
  { defaultCollapsed }: { defaultCollapsed?: (line: string) => boolean } = {},
) {
  const [storedCollapsed, setStoredCollapsed] = useState(loadCollapsedSections);
  const [expandedSections, setExpandedSections] = useState(loadExpandedSections);
  /** Latest items and option for `toggleSection`, which stays stable for the memoized rows. */
  const latestRef = useRef({ items, defaultCollapsed });
  latestRef.current = { items, defaultCollapsed };

  // A default-collapsed line follows the expanded set only, which `toggleSection` flips;
  // the same line may be collapsed in a list without the default, which must not pin it here.
  const collapsedSections = useMemo(() => {
    if (!defaultCollapsed) return storedCollapsed;
    const collapsed = new Set([...storedCollapsed].filter((line) => !defaultCollapsed(line)));
    for (const { source: line } of items) {
      if (defaultCollapsed(line) && !expandedSections.has(line)) collapsed.add(line);
    }
    return collapsed;
  }, [items, defaultCollapsed, storedCollapsed, expandedSections]);

  const toggleSection = useCallback((index: number) => {
    const { items, defaultCollapsed } = latestRef.current;
    const line = items[index]?.source;
    if (!line) return;
    if (defaultCollapsed?.(line)) {
      setExpandedSections((prev) => toggledLines(EXPANDED_SECTIONS_KEY, prev, line));
      return;
    }
    setStoredCollapsed((prev) => toggledLines(COLLAPSED_SECTIONS_KEY, prev, line));
  }, []);
  /** Keeps a renamed section collapsed, as the state is keyed by its marker line. */
  const renameCollapsedSection = useCallback((line: string, name: string) => {
    setStoredCollapsed((prev) => renamedLines(COLLAPSED_SECTIONS_KEY, prev, line, name));
    setExpandedSections((prev) => renamedLines(EXPANDED_SECTIONS_KEY, prev, line, name));
  }, []);

  return { collapsedSections, toggleSection, renameCollapsedSection };
}
