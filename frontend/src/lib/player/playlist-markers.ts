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

/**
 * `name` without the brackets and leading slashes that would make it end
 * the marker early or turn it into a closing marker.
 */
export function sanitizeSectionName(name: string): string {
  return name.replace(/[[\]]/g, "").replace(/^\s*\/+/, "").trim();
}

/**
 * Section start or end marker `line` with its name replaced by `name`.
 * The hyphens stay as they are, which keeps the line unique.
 */
export function renameSectionMarker(line: string, name: string): string {
  const clean = sanitizeSectionName(name);
  return line.replace(/\[(\/?)[^\]]*\]/, (_, slash: string) => `[${slash}${clean}]`);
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
 * Indices of the section starting at line `start`: its marker, its rows,
 * and its closing marker when it has one.
 */
export function sectionBlock(lines: readonly string[], start: number): number[] {
  const sections = playlistSections(lines);
  const ends = sectionEnds(lines);
  return lines
    .map((_, index) => index)
    .filter((index) => index === start || sections[index] === start || ends.get(index) === start);
}

/**
 * Whether the section block starting at line `start` may be moved in front
 * of line `index` (`lines.length` appends) without changing other sections:
 * never between the rows of another section, and, for a block without a
 * closing marker, only in front of a marker, so that no row joins it.
 */
export function sectionDropTargets(
  lines: readonly string[],
  start: number,
): (index: number) => boolean {
  const sections = playlistSections(lines);
  const ends = sectionEnds(lines);
  const closed = [...ends.values()].includes(start);
  return (index) => {
    if (index >= lines.length) return true;
    if (sections[index] != null || ends.has(index)) return false;
    return closed || parsePlaylistMarker(lines[index]!) != null;
  };
}

/**
 * Playlist order after moving the section block starting at line `start`
 * in front of the `to`-th line outside of it (`reorderMany` counts the same):
 * original line indices, plus a closing marker when one is needed.
 * A section above the block that ended at the block's start marker
 * is closed at the vacated place, so that the rows below the block,
 * which belonged to no section, do not join it.
 */
export function moveSection(
  lines: readonly string[],
  start: number,
  to: number,
): (number | string)[] {
  const block = sectionBlock(lines, start);
  const inBlock = new Set(block);
  const order: (number | string)[] = lines.map((_, index) => index).filter((i) => !inBlock.has(i));
  const above =
    parsePlaylistMarker(lines[start - 1] ?? "")?.kind === "section"
      ? start - 1
      : (playlistSections(lines)[start - 1] ?? null);
  const after = block[block.length - 1]! + 1;
  const vacated = order.indexOf(after);
  let at = Math.max(0, Math.min(to, order.length));
  const marker = above == null ? null : parsePlaylistMarker(lines[above]!);
  if (marker?.kind === "section" && vacated >= 0 && !parsePlaylistMarker(lines[after]!) && at !== vacated) {
    order.splice(vacated, 0, formatPlaylistMarker(`/${marker.name}`, lines));
    if (at > vacated) at += 1;
  }
  order.splice(at, 0, ...block);
  return order;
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
