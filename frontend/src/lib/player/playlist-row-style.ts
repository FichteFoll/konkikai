/** Why a playlist row's title is not shown in the default colour; `null` when it is. */
export type RowTitleState = "missing" | "network" | "played" | null;

/**
 * The title colour state of a playlist row.
 * A missing file wins over a network URL, which wins over a played row.
 */
export function rowTitleState(row: {
  missing: boolean;
  network: boolean;
  played: boolean;
}): RowTitleState {
  if (row.missing) return "missing";
  if (row.network) return "network";
  if (row.played) return "played";
  return null;
}
