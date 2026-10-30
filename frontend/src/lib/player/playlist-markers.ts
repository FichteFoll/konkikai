/**
 * Playlist marker lines: plain separators (10+ leading '-') and named
 * section markers such as `-----[name]-----`, closed by `-----[/name]-----`
 * or implicitly by the next marker of any kind.
 */
export type PlaylistMarker =
  | { kind: "separator" }
  | { kind: "section"; name: string }
  | { kind: "sectionEnd"; name: string };

const MARKER = /^\s*-{10,}/;
const SECTION = /^\s*-{10,}\s*\[(\/?)([^\]]+)\]\s*-*\s*$/;

/** Hyphens on each side of a marker written by the app. */
const PADDING = 25;

export function parsePlaylistMarker(line: string): PlaylistMarker | null {
  if (!MARKER.test(line)) return null;
  const m = line.match(SECTION);
  const name = m?.[2]?.trim();
  if (!m || !name) return { kind: "separator" };
  return { kind: m[1] ? "sectionEnd" : "section", name };
}

/** Hyphens outside of the bracketed section name. */
function paddingLength(line: string): number {
  return line.replace(/\[[^\]]*\]/, "").split("-").length - 1;
}

/**
 * Marker line for `name` (plain separator when blank), padded with extra
 * trailing hyphens until no marker in `existing` has as many hyphens.
 * The playlist rejects duplicate entries, and some Syncplay clients treat
 * markers with the same number of hyphens as duplicates.
 */
export function formatPlaylistMarker(name: string, existing: readonly string[]): string {
  const clean = name.replace(/[[\]]/g, "").trim();
  const side = "-".repeat(PADDING);
  let line = clean ? `${side}[${clean}]${side}` : `${side}${side}`;
  const taken = new Set(
    existing.filter((other) => parsePlaylistMarker(other)).map(paddingLength),
  );
  while (taken.has(paddingLength(line))) line += "-";
  return line;
}

/**
 * Index of the section marker each line belongs to, or null outside of
 * sections. Marker lines themselves belong to no section.
 */
export function playlistSections(lines: readonly string[]): (number | null)[] {
  let open: number | null = null;
  return lines.map((line, index) => {
    const marker = parsePlaylistMarker(line);
    if (!marker) return open;
    open = marker.kind === "section" ? index : null;
    return null;
  });
}

/**
 * `[/name]` lines that close an open section, mapped to the index of that
 * section's start. A stray closing marker outside of any section is not
 * included.
 */
export function sectionEnds(lines: readonly string[]): Map<number, number> {
  const ends = new Map<number, number>();
  let open: number | null = null;
  lines.forEach((line, index) => {
    const marker = parsePlaylistMarker(line);
    if (!marker) return;
    if (marker.kind === "sectionEnd" && open != null) ends.set(index, open);
    open = marker.kind === "section" ? index : null;
  });
  return ends;
}

/**
 * Playlist order after wrapping the `selected` lines in a new section:
 * original line indices, plus the new start and end marker lines.
 * The section takes the place of the first selected line, or goes in front
 * of line `at` when given (`lines.length` appends). Selected markers stay
 * where they are, since they would end the section early.
 * Returns null when there is neither a selection nor a position.
 */
export function wrapInSection(
  lines: readonly string[],
  selected: ReadonlySet<number>,
  name: string,
  at?: number,
): (number | string)[] | null {
  const moving = lines
    .map((_, index) => index)
    .filter((index) => selected.has(index) && !parsePlaylistMarker(lines[index]!));
  const movingSet = new Set(moving);
  const anchor = at ?? moving[0];
  if (anchor == null) return null;
  const clean = name.trim();
  const start = formatPlaylistMarker(clean, lines);
  const section = [start, ...moving, formatPlaylistMarker(`/${clean}`, [...lines, start])];
  const order: (number | string)[] = [];
  lines.forEach((_, index) => {
    if (index === anchor) order.push(...section);
    if (!movingSet.has(index)) order.push(index);
  });
  if (anchor >= lines.length) order.push(...section);
  return order;
}
