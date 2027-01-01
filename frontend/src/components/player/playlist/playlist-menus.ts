import { createContext, useContext } from "react";

/**
 * Playlist sheet menu gate.
 * - `sheetOpen`: row menus inside the narrow sheet may only stay open while true.
 * - `allowOpen`: false for a short time after the sheet closes so a trailing
 *   event from the back gesture cannot open the current-item menu on the page
 *   underneath (Firefox mobile is especially prone to this).
 */
export type PlaylistMenusGate = {
  sheetOpen: boolean;
  allowOpen: boolean;
};

const defaultGate: PlaylistMenusGate = { sheetOpen: true, allowOpen: true };

export const PlaylistMenusContext = createContext<PlaylistMenusGate>(defaultGate);

export function usePlaylistMenusGate() {
  return useContext(PlaylistMenusContext);
}

/** How long menu opens are blocked after the playlist sheet starts closing. */
export const MENU_SUPPRESS_MS = 500;

let suppressUntil = 0;
let blocking = false;

const BLOCK_EVENTS = ["pointerdown", "pointerup", "click", "touchstart", "touchend"] as const;

function isMenuTrigger(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  return !!target.closest(
    '[data-radix-dropdown-menu-trigger], [data-slot="dropdown-menu-trigger"], button[aria-haspopup="menu"]',
  );
}

function blockMenuTriggerEvent(event: Event) {
  if (Date.now() >= suppressUntil) {
    stopMenuOpenBlocking();
    return;
  }
  if (!isMenuTrigger(event.target)) return;
  event.preventDefault();
  event.stopPropagation();
}

function stopMenuOpenBlocking() {
  if (!blocking) return;
  blocking = false;
  for (const type of BLOCK_EVENTS) {
    document.removeEventListener(type, blockMenuTriggerEvent, true);
  }
}

/**
 * Synchronously block menu-trigger events and report allowOpen=false until `ms` elapses.
 * Must run in the same turn as the sheet close (not only in an effect), so a trailing
 * click from the back gesture cannot open the now-playing … menu.
 */
export function suppressPlaylistMenuOpens(ms: number = MENU_SUPPRESS_MS) {
  suppressUntil = Math.max(suppressUntil, Date.now() + ms);
  if (blocking) return;
  blocking = true;
  for (const type of BLOCK_EVENTS) {
    document.addEventListener(type, blockMenuTriggerEvent, true);
  }
  window.setTimeout(() => {
    if (Date.now() >= suppressUntil) stopMenuOpenBlocking();
  }, ms + 50);
}

export function playlistMenuOpensAllowed() {
  return Date.now() >= suppressUntil;
}
