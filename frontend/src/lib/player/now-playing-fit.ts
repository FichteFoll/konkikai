/** The info panel is hidden rather than shown lower than this. */
export const PANEL_MIN_PX = 160;
/** The thumbnail is hidden rather than shrunk below this height. */
export const THUMBNAIL_MIN_PX = 96;

export type FitInput = {
  /** The now-playing root's content height, as given by its parent. */
  columnHeight: number;
  columnWidth: number;
  /** Height of the fixed blocks (title row and controls), measured, without gaps. */
  fixedHeight: number;
  /** The root's row gap. */
  gap: number;
  /** Number of fixed blocks. */
  fixedCount: number;
  /** Width / height. */
  thumbnailAspect: number;
  /** The widest the thumbnail may be, e.g. the column width or a cap for audio art. */
  thumbnailMaxWidth: number;
};

/** `thumbnailHeight` null: the thumbnail is not shown. */
export type Fit = { thumbnailHeight: number | null; showPanel: boolean };

/**
 * Decides how the now-playing column fits its height:
 * the thumbnail first shrinks, then disappears, and only then is the info panel hidden.
 * Without the panel, the thumbnail may use the space again.
 */
export function fitNowPlaying(input: FitInput): Fit {
  const { columnHeight, columnWidth, fixedHeight, gap, fixedCount } = input;
  const available = columnHeight - fixedHeight - gap * (fixedCount - 1);
  const natural = Math.min(columnWidth, input.thumbnailMaxWidth) / input.thumbnailAspect;
  // Each shown thumbnail or panel costs one gap.
  const panelCost = gap + PANEL_MIN_PX;

  if (available >= natural + gap + panelCost) {
    return { thumbnailHeight: natural, showPanel: true };
  }
  const shrunk = available - gap - panelCost;
  if (shrunk >= THUMBNAIL_MIN_PX) return { thumbnailHeight: shrunk, showPanel: true };
  if (available >= panelCost) return { thumbnailHeight: null, showPanel: true };

  const alone = Math.min(natural, available - gap);
  return { thumbnailHeight: alone >= THUMBNAIL_MIN_PX ? alone : null, showPanel: false };
}
