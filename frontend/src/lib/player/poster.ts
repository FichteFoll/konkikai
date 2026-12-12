/** Stable `poster-N` palette index (0-7) for a title, via FNV-1a. */
export function posterIndex(title: string) {
  let hash = 2166136261;
  for (let i = 0; i < title.length; i += 1) {
    hash ^= title.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return Math.abs(hash) % 8;
}
