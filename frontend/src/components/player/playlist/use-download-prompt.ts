import { useCallback, useEffect, useRef, useState } from "react";
import type { MediaItem } from "@/lib/player/types";

const NEVER_PARTIAL = (_source: string) => false;

type DownloadPrompt = {
  item: MediaItem;
  /** Opened for the focused entry: closes when the focus moves on before an action is chosen. */
  followsFocus: boolean;
};

/**
 * The episode download dialog, opened from a row's menu
 * or automatically whenever the playlist focus moves to an entry missing locally,
 * whoever moved it.
 * The focus at mount is not a move, so reloading the page does not open the dialog.
 */
export function useDownloadPrompt(
  items: MediaItem[],
  currentId: string | null,
  isMissing: (source: string) => boolean,
  isPartial: (source: string) => boolean = NEVER_PARTIAL,
) {
  const [prompt, setPrompt] = useState<DownloadPrompt | null>(null);
  const actionChosenRef = useRef(false);
  /** Last focused entry and whether it was already offered for download. */
  const focusRef = useRef({ id: currentId, prompted: true });

  const open = useCallback((item: MediaItem, followsFocus: boolean) => {
    actionChosenRef.current = false;
    setPrompt({ item, followsFocus });
  }, []);
  const openFromMenu = useCallback((item: MediaItem) => open(item, false), [open]);
  /** For an entry about to be focused, e.g. on double-click. */
  const openForFocus = useCallback((item: MediaItem) => open(item, true), [open]);
  const close = useCallback(() => setPrompt(null), []);
  const markActionChosen = useCallback(() => {
    actionChosenRef.current = true;
  }, []);

  useEffect(() => {
    // A playlist that is briefly empty while syncing does not count as a focus move
    if (currentId == null) return;
    const focus = focusRef.current;
    const moved = focus.id !== currentId;
    if (moved) {
      focus.id = currentId;
      focus.prompted = false;
    }
    if (prompt) {
      const untouched = prompt.followsFocus && !actionChosenRef.current;
      // Only a move closes it: a double-click opens it before the focus follows.
      // Closing re-runs this effect, which may then offer the newly focused entry.
      const movedAway = moved && prompt.item.id !== currentId;
      if (
        untouched &&
        (movedAway || !isMissing(prompt.item.source) || isPartial(prompt.item.source))
      ) {
        setPrompt(null);
        return;
      }
      if (prompt.item.id === currentId) focus.prompted = true;
      // Another entry's dialog stays in use; the focused one is offered once it closes
      return;
    }
    if (focus.prompted) return;
    const item = items.find((it) => it.id === currentId);
    // Availability may still be checking: offered once the check reports it missing
    if (!item || !isMissing(item.source) || isPartial(item.source)) return;
    focus.prompted = true;
    open(item, true);
  }, [items, currentId, isMissing, isPartial, prompt, open]);

  return { prompt, openFromMenu, openForFocus, close, markActionChosen };
}
