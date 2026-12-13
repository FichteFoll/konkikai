import { useEffect } from "react";

let activeLocks = 0;
let savedOverflow = "";

/** Hides page scrolling while `active`. Nested locks release only when the last one ends. */
export function useBodyScrollLock(active: boolean): void {
  useEffect(() => {
    if (!active) return;
    if (activeLocks++ === 0) {
      savedOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
    }
    return () => {
      if (--activeLocks === 0) document.body.style.overflow = savedOverflow;
    };
  }, [active]);
}
