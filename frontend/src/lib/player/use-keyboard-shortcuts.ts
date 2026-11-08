import { useEffect } from "react";
import { usePlayerStore } from "@/lib/player/store";

function isTextEntry(target: HTMLElement | null): boolean {
  if (!target) return false;
  return target.isContentEditable || !!target.closest("input, textarea, select");
}

/** Ctrl+F, or Cmd+F on macOS; any other modifier combination is not ours. */
function isFilterShortcut(event: KeyboardEvent): boolean {
  if (event.altKey || event.shiftKey || event.key.toLowerCase() !== "f") return false;
  return event.ctrlKey !== event.metaKey;
}

/** `?` however the layout produces it (usually Shift+/), without Ctrl, Cmd or Alt. */
function isHelpShortcut(event: KeyboardEvent): boolean {
  return event.key === "?" && !event.ctrlKey && !event.metaKey && !event.altKey;
}

function currentVolume() {
  const { players, selectedPlayer } = usePlayerStore.getState();
  return players[selectedPlayer]?.volume ?? 0.7;
}

/**
 * Playback keys (Space, arrows, N, P, M), Delete for the playlist selection,
 * Ctrl/Cmd+F to open the playlist filter, and `?` to open the playlist help.
 * `onDeleteSelection` is set only while rows are selected.
 */
export function useKeyboardShortcuts({
  enabled,
  onDeleteSelection,
}: {
  enabled: boolean;
  onDeleteSelection?: () => void;
}) {
  const skipSeconds = usePlayerStore((s) => s.skipSeconds);
  const playPause = usePlayerStore((s) => s.playPause);
  const previous = usePlayerStore((s) => s.previous);
  const next = usePlayerStore((s) => s.next);
  const seekRelative = usePlayerStore((s) => s.seekRelative);
  const setVolume = usePlayerStore((s) => s.setVolume);
  const toggleMute = usePlayerStore((s) => s.toggleMute);
  const openPlaylistFilter = usePlayerStore((s) => s.openPlaylistFilter);
  const openPlaylistHelp = usePlayerStore((s) => s.openPlaylistHelp);

  useEffect(() => {
    let lastSpaceAt = 0;
    const onKey = (event: KeyboardEvent) => {
      if (isFilterShortcut(event)) {
        // The log is exempt so the browser's find can search its text.
        if (document.activeElement?.closest("[data-room-log]")) return;
        // Modals are exempt wherever focus is: sheets do not take focus,
        // and the filter behind a backdrop is unreachable.
        if (document.querySelector("[aria-modal='true']")) return;
        event.preventDefault();
        openPlaylistFilter();
        return;
      }
      if (isHelpShortcut(event)) {
        if (isTextEntry(event.target as HTMLElement | null)) return;
        if (document.querySelector("[aria-modal='true']")) return;
        event.preventDefault();
        openPlaylistHelp();
        return;
      }
      // Ignore key-repeat (holding space) and focused form/controls —
      // otherwise Space both activates a focused <button> *and* playPause().
      if (event.repeat || !enabled) return;
      const target = event.target as HTMLElement | null;
      // Delete only conflicts with text entry, not with a focused row or button.
      if (event.key === "Delete" && onDeleteSelection && !isTextEntry(target)) {
        event.preventDefault();
        onDeleteSelection();
        return;
      }
      if (target) {
        const tag = target.tagName;
        if (
          tag === "INPUT" ||
          tag === "TEXTAREA" ||
          tag === "SELECT" ||
          tag === "BUTTON" ||
          tag === "A" ||
          target.isContentEditable ||
          target.closest("button, a, input, textarea, select, [role='button'], [role='menuitem']")
        ) {
          return;
        }
      }
      if (event.code === "Space" || event.key === " ") {
        // Debounce: rapid Space + flaky extensions has taken tabs down before
        const now = Date.now();
        if (now - lastSpaceAt < 250) return;
        lastSpaceAt = now;
        event.preventDefault();
        playPause();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        seekRelative(-skipSeconds);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        seekRelative(skipSeconds);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        setVolume(Math.min(1, currentVolume() + 0.05));
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        setVolume(Math.max(0, currentVolume() - 0.05));
      } else if (event.key === "n" || event.key === "N") {
        next();
      } else if (event.key === "p" || event.key === "P") {
        previous();
      } else if (event.key === "m" || event.key === "M") {
        toggleMute();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    enabled,
    onDeleteSelection,
    playPause,
    seekRelative,
    skipSeconds,
    setVolume,
    next,
    previous,
    toggleMute,
    openPlaylistFilter,
    openPlaylistHelp,
  ]);
}
