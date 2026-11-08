/**
 * State of one settings text field that saves on blur.
 * Kept free of `@/` imports so that it runs under `node --experimental-strip-types`.
 */

export type FieldStatus = "idle" | "saving" | "saved" | "error";

export type FieldState = {
  /** What the field shows and the user edits. */
  draft: string;
  /** The value the server last reported. */
  saved: string;
  /** Whether `saved` came from the server; an unloaded field never commits. */
  loaded: boolean;
  status: FieldStatus;
  error?: string;
  /** The draft sent by the running save. */
  committing?: string;
};

export type FieldAction =
  | { type: "load"; value: string }
  | { type: "edit"; value: string }
  | { type: "commitStart" }
  | { type: "commitOk"; value: string }
  /** Also used for a draft that failed validation and was never sent. */
  | { type: "commitFail"; error: string }
  /** Ends the transient `saved` status. */
  | { type: "settle" };

export function initialFieldState(): FieldState {
  return { draft: "", saved: "", loaded: false, status: "idle" };
}

export function fieldReducer(state: FieldState, action: FieldAction): FieldState {
  switch (action.type) {
    case "load": {
      const dirty = state.draft !== state.saved;
      return {
        ...state,
        saved: action.value,
        draft: dirty ? state.draft : action.value,
        loaded: true,
      };
    }
    case "edit":
      if (state.status === "saving") return { ...state, draft: action.value };
      return { ...state, draft: action.value, status: "idle", error: undefined };
    case "commitStart":
      return { ...state, status: "saving", error: undefined, committing: state.draft };
    case "commitOk":
      return {
        ...state,
        saved: action.value,
        draft: state.draft === state.committing ? action.value : state.draft,
        status: "saved",
        committing: undefined,
      };
    case "commitFail":
      return { ...state, status: "error", error: action.error, committing: undefined };
    case "settle":
      return state.status === "saved" ? { ...state, status: "idle" } : state;
  }
}

export function needsCommit(state: FieldState): boolean {
  return state.loaded && state.draft !== state.saved && state.status !== "saving";
}
