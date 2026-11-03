import { useEffect, useRef } from "react";

type Handler = { current: () => void };

/** Open layers in mounting order; only the topmost one reacts to Escape. */
const stack: Handler[] = [];

function onKeyDown(event: KeyboardEvent) {
  // Radix menus dismiss themselves first and mark the event as handled
  if (event.key !== "Escape" || event.defaultPrevented) return;
  const top = stack.at(-1);
  if (!top) return;
  event.preventDefault();
  top.current();
}

/**
 * Calls `onEscape` when Escape is pressed while `active`, unless a layer
 * that became active later (e.g. a dialog opened from within a sheet) is
 * still open.
 */
export function useEscapeKey(onEscape: () => void, active = true) {
  const handler = useRef(onEscape);
  handler.current = onEscape;

  useEffect(() => {
    if (!active) return;
    if (stack.length === 0) window.addEventListener("keydown", onKeyDown);
    stack.push(handler);
    return () => {
      stack.splice(stack.indexOf(handler), 1);
      if (stack.length === 0) window.removeEventListener("keydown", onKeyDown);
    };
  }, [active]);
}
