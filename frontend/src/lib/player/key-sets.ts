/** Keeps the previous set (and so React state identity) when `next` holds the same keys. */
export function keepIfEqual<T>(prev: Set<T>, next: Set<T>): Set<T> {
  if (prev.size !== next.size) return next;
  for (const key of next) if (!prev.has(key)) return next;
  return prev;
}
