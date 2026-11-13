export type EpisodeCandidate = {
  name: string;
  exact: boolean;
  local: boolean;
  partial: boolean;
  remote_path: string | null;
};

export type EpisodeCandidatesPayload =
  | {
      ok: true;
      name: string;
      query: string;
      candidates: EpisodeCandidate[];
      remote_error: string | null;
    }
  | { ok: false; error: string };

export type CandidateAction = "download" | "none" | "unavailable";

export function candidateAction(c: EpisodeCandidate): CandidateAction {
  if (c.local && !c.partial) return "none";
  return c.remote_path ? "download" : "unavailable";
}

export function offersAddBelow(c: EpisodeCandidate): boolean {
  return !c.exact && candidateAction(c) !== "unavailable";
}

export function candidateStatusLabel(c: EpisodeCandidate): string {
  if (c.local && !c.partial) return "on disk";
  if (c.partial) return c.remote_path ? "partial" : "cannot resume";
  return "remote";
}
