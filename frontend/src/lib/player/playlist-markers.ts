/**
 * Playlist marker lines: plain separators (10+ leading '-') and named
 * section markers such as `-----[name]-----`, closed by `-----[/name]-----`
 * or implicitly by the next marker of any kind.
 */
export type PlaylistMarker =
  { kind: "separator" } | { kind: "section"; name: string } | { kind: "sectionEnd"; name: string };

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
 * Playlist line treated as a separator by "play next": any marker line.
 * Typical Syncplay room lines look like "--------------------------------------------------------".
 */
export function isPlaylistSeparator(path: string): boolean {
  return MARKER.test(path);
}

/**
 * Bounds `[start, end)` of the region around line `index`: the lines between
 * the nearest marker lines above and below it. Markers in `exclude` do not
 * bound regions, since they are about to move.
 */
export function playlistRegion(
  paths: readonly string[],
  index: number,
  exclude?: ReadonlySet<number>,
): [number, number] {
  const isBound = (i: number) => !exclude?.has(i) && isPlaylistSeparator(paths[i]!);
  let start = index;
  while (start > 0 && !isBound(start - 1)) start--;
  let end = index + 1;
  while (end < paths.length && !isBound(end)) end++;
  return [start, end];
}

/**
 * True when "play next" of the lines at `indices` turns into "queue":
 * some of them lie outside of the region of the playing line `current`,
 * so they go to the end of that region instead of right after it.
 */
export function isQueueAction(
  indices: readonly number[],
  paths: readonly string[],
  current: number,
): boolean {
  if (current < 0 || current >= paths.length) return false;
  const [start, end] = playlistRegion(paths, current, new Set(indices));
  return indices.some((i) => i !== current && (i < start || i >= end));
}

/**
 * `isQueueAction([i], paths, current)` for every row `i`, computed in one pass.
 * The region of `current` is found once; row `i` queues unless it is `current`,
 * lies inside the region, or is a marker directly bounding it
 * (`isQueueAction` excludes the row itself from the bounds,
 * which lets the region extend past that marker).
 */
export function queueActionsByRow(paths: readonly string[], current: number): boolean[] {
  if (current < 0 || current >= paths.length) return paths.map(() => false);
  const [start, end] = playlistRegion(paths, current);
  return paths.map((_, i) => !(i === current || (i >= start - 1 && i <= end)));
}

/**
 * True when "play next" of rows appended to the playlist turns into "queue":
 * a marker follows the playing line `current`.
 */
export function isQueueActionForAppended(paths: readonly string[], current: number): boolean {
  if (current < 0 || current >= paths.length) return false;
  return playlistRegion(paths, current)[1] < paths.length;
}

/**
 * `name` without the brackets and leading slashes that would make it end
 * the marker early or turn it into a closing marker.
 */
export function sanitizeSectionName(name: string): string {
  return name
    .replace(/[[\]]/g, "")
    .replace(/^\s*\/+/, "")
    .trim();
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
  const taken = new Set(existing.filter((other) => parsePlaylistMarker(other)).map(paddingLength));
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
 * `selected` line indices with each selected section start expanded to its
 * block, so that a dragged section always takes its rows along.
 */
export function withSectionBlocks(
  lines: readonly string[],
  selected: ReadonlySet<number>,
): Set<number> {
  const out = new Set(selected);
  for (const index of selected) {
    if (parsePlaylistMarker(lines[index] ?? "")?.kind !== "section") continue;
    for (const member of sectionBlock(lines, index)) out.add(member);
  }
  return out;
}

/**
 * Index for a marker added below line `index`: right below it,
 * or below its whole section, since the marker would split the section.
 */
export function markerInsertIndex(lines: readonly string[], index: number): number {
  const start =
    parsePlaylistMarker(lines[index] ?? "")?.kind === "section"
      ? index
      : playlistSections(lines)[index];
  if (start == null) return index + 1;
  return Math.max(...sectionBlock(lines, start)) + 1;
}

/**
 * Whether a drag that contains a section or a separator may drop in front of
 * line `index` (`lines.length` appends): only in front of or behind other
 * sections, never between their rows, which a marker would split.
 */
export function sectionDropTargets(lines: readonly string[]): (index: number) => boolean {
  const sections = playlistSections(lines);
  const ends = sectionEnds(lines);
  return (index) => index >= lines.length || (sections[index] == null && !ends.has(index));
}

/**
 * Playlist order after moving the `moving` lines, in their order, in front of
 * the `to`-th line outside of them (`reorderMany` counts the same):
 * original line indices, plus the closing markers needed so that every row
 * stays in its section, or leaves it when moved without its section.
 * Such a marker closes a section that would otherwise take in the rows
 * that follow it after the move: rows behind a moved section without a
 * closing marker, or rows below a section that was moved away from where
 * it ended an unclosed section above it.
 * Sections in `moving` must be complete (see `withSectionBlocks`),
 * and `to` must not lie inside another section (see `sectionDropTargets`).
 */
export function moveWithSections(
  lines: readonly string[],
  moving: ReadonlySet<number>,
  to: number,
): (number | string)[] {
  const sections = playlistSections(lines);
  const indices = lines.map((_, index) => index);
  const rest = indices.filter((index) => !moving.has(index));
  const at = Math.max(0, Math.min(to, rest.length));
  const order = [
    ...rest.slice(0, at),
    ...indices.filter((index) => moving.has(index)),
    ...rest.slice(at),
  ];
  const sectionOf = (index: number) => {
    const start = sections[index];
    return start != null && moving.has(start) === moving.has(index) ? start : null;
  };
  const taken = [...lines];
  const out: (number | string)[] = [];
  let open: number | null = null;
  for (const index of order) {
    const marker = parsePlaylistMarker(lines[index]!);
    if (marker) {
      open = marker.kind === "section" ? index : null;
    } else if (open != null && sectionOf(index) !== open) {
      const { name } = parsePlaylistMarker(lines[open]!) as { name: string };
      const closer = formatPlaylistMarker(`/${name}`, taken);
      taken.push(closer);
      out.push(closer);
      open = null;
    }
    out.push(index);
  }
  return out;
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
