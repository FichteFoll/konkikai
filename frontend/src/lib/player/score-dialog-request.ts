import { create } from "zustand";

export type ScoreDialogRequest = { mediaId: number; title: string };

/** The show the score dialog asks about; raised from the AniList toast, outside React. */
export const useScoreDialogRequest = create<{ request: ScoreDialogRequest | null }>(() => ({
  request: null,
}));

export function openScoreDialog(request: ScoreDialogRequest) {
  useScoreDialogRequest.setState({ request });
}

export function closeScoreDialog() {
  useScoreDialogRequest.setState({ request: null });
}
