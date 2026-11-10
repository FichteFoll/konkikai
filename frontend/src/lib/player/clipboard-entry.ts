/** The entry to add from clipboard text: its first non-empty line, trimmed; null when there is none. */
export function clipboardEntry(text: string): string | null {
  for (const line of text.split(/\r?\n/)) {
    const entry = line.trim();
    if (entry) return entry;
  }
  return null;
}
