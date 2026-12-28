export type SwipeDirection = "left" | "right";
export type SwipeActionId =
  "playNext" | "toggleSelect" | "remove" | "playNow" | "openAnilist" | "addNextEpisode" | "none";

export const DEFAULT_SWIPE_ACTIONS: Record<SwipeDirection, SwipeActionId> = {
  left: "remove",
  right: "playNext",
};

/** Settings options, in this order. */
export const SWIPE_ACTION_OPTIONS: readonly { value: SwipeActionId; label: string }[] = [
  { value: "playNext", label: "Play next / queue" },
  { value: "toggleSelect", label: "Select" },
  { value: "remove", label: "Remove" },
  { value: "playNow", label: "Play now" },
  { value: "openAnilist", label: "Open AniList" },
  { value: "addNextEpisode", label: "Add next episode" },
  { value: "none", label: "Nothing" },
];

/** A known id, or the default of `direction`. */
export function parseSwipeAction(value: unknown, direction: SwipeDirection): SwipeActionId {
  const known = SWIPE_ACTION_OPTIONS.find((option) => option.value === value);
  return known ? known.value : DEFAULT_SWIPE_ACTIONS[direction];
}

export type SwipeRowContext = { isMarker: boolean; hasEpisode: boolean; hasAnilistId: boolean };

/** `action`, or "none" when it does not apply to the row. */
export function swipeActionFor(action: SwipeActionId, row: SwipeRowContext): SwipeActionId {
  switch (action) {
    case "playNow":
      return row.isMarker ? "none" : action;
    case "openAnilist":
      return row.isMarker || !row.hasAnilistId ? "none" : action;
    case "addNextEpisode":
      return row.isMarker || !row.hasEpisode ? "none" : action;
    default:
      return action;
  }
}

/** True for playNext and remove: on a selected row they act on the whole selection. */
export function swipeActsOnSelection(action: SwipeActionId): boolean {
  return action === "playNext" || action === "remove";
}

/** Whether the row menu starts with the playback entries: not when a swipe already plays next. */
export function rowMenuStartsWithPlayback(actions: Record<SwipeDirection, SwipeActionId>): boolean {
  return actions.left !== "playNext" && actions.right !== "playNext";
}

/** Short uppercase-rendered reveal label. */
export function swipeRevealLabel(
  action: SwipeActionId,
  row: { selected: boolean; queue: boolean },
): string {
  switch (action) {
    case "playNext":
      return row.queue ? "Queue" : "Next";
    case "toggleSelect":
      return row.selected ? "Unpick" : "Select";
    case "remove":
      return "Remove";
    case "playNow":
      return "Play";
    case "openAnilist":
      return "AniList";
    case "addNextEpisode":
      return "Next ep";
    case "none":
      return "";
  }
}

const HELP: Record<SwipeActionId, string> = {
  playNext:
    "Plays the row next, or queues it above the separator line when it is below it. Rows of a sub-playlist are always queued. On a selected row, does this for the whole selection.",
  toggleSelect: "Selects or deselects the row.",
  remove:
    "Removes the row, or the whole selection on a selected row. Sections with rows ask first. The toast offers Undo.",
  playNow: "Plays it now.",
  openAnilist: "Opens the show on AniList, when the row is matched.",
  addNextEpisode:
    "Adds the episode after the row's episode below the row, or at the end when the row was already played.",
  none: "Does nothing.",
};

/** Sentence for the help sheet. */
export function swipeActionHelp(action: SwipeActionId): string {
  return HELP[action];
}

/** Horizontal row offset for a drag of `dx` px, limited to +-max and to enabled directions. */
export function clampSwipeOffset(
  dx: number,
  actions: Record<SwipeDirection, SwipeActionId>,
  max = 140,
): number {
  const offset = Math.max(-max, Math.min(max, dx));
  if (offset < 0 && actions.left === "none") return 0;
  if (offset > 0 && actions.right === "none") return 0;
  return offset;
}
