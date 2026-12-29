/** AniList's score formats; a score is always in the account format's native scale, 0 meaning "no score". */
export type ScoreFormat = "POINT_100" | "POINT_10_DECIMAL" | "POINT_10" | "POINT_5" | "POINT_3";

export type ScoreControl =
  | { kind: "smileys"; max: 3 }
  | { kind: "stars"; max: 5 }
  | { kind: "buttons"; max: 10 }
  | { kind: "half-buttons"; max: 10; step: 0.5; decimals: 1 }
  | { kind: "slider"; max: 100; step: 1; decimals: 0 };

export type ScoreInput = { ok: true; value: number } | { ok: false; error: string };

const SCORE_FORMATS: readonly ScoreFormat[] = [
  "POINT_100",
  "POINT_10_DECIMAL",
  "POINT_10",
  "POINT_5",
  "POINT_3",
];

const SMILEYS = [":(", ":|", ":)"];

/** Same rules as the backend's `normalize_format`: unknown formats fall back to `POINT_100`. */
export function normalizeScoreFormat(raw: string | null | undefined): ScoreFormat {
  const format = (raw ?? "").toUpperCase().replaceAll("-", "_");
  return SCORE_FORMATS.find((f) => f === format) ?? "POINT_100";
}

export function scoreControl(format: ScoreFormat): ScoreControl {
  switch (format) {
    case "POINT_3":
      return { kind: "smileys", max: 3 };
    case "POINT_5":
      return { kind: "stars", max: 5 };
    case "POINT_10":
      return { kind: "buttons", max: 10 };
    case "POINT_10_DECIMAL":
      return { kind: "half-buttons", max: 10, step: 0.5, decimals: 1 };
    case "POINT_100":
      return { kind: "slider", max: 100, step: 1, decimals: 0 };
  }
}

/** Decimals AniList stores for the format. */
export function scoreDecimals(format: ScoreFormat): number {
  return format === "POINT_10_DECIMAL" ? 1 : 0;
}

/** The half step at or below a score, e.g. 7 for 7.3. */
export function stepBelow(score: number): number {
  return Math.floor(score * 2) / 2;
}

/** Parses a typed score from 1 to the format's maximum; 0 ("no score") is not selectable. */
export function parseScoreInput(raw: string, format: ScoreFormat): ScoreInput {
  const { max } = scoreControl(format);
  const decimals = scoreDecimals(format);
  const error =
    decimals === 0
      ? `Enter a number from 1 to ${max}`
      : `Enter a number from 1 to ${max} with at most one decimal`;
  const text = raw.trim().replace(",", ".");
  if (!/^\d+(\.\d+)?$/.test(text)) return { ok: false, error };
  const value = Number(text);
  if (value < 1 || value > max) return { ok: false, error };
  const scaled = value * 10 ** decimals;
  // Compared with a tolerance against floating point error, as the backend does
  if (Math.abs(scaled - Math.round(scaled)) > 1e-9) return { ok: false, error };
  return { ok: true, value };
}

/** The score in the format's own notation, e.g. `:)`, `4/5` or `7.5/10`. */
export function formatScore(score: number, format: ScoreFormat): string {
  if (format === "POINT_3") return SMILEYS[Math.round(score) - 1] ?? String(score);
  return `${score}/${scoreControl(format).max}`;
}

const SCORE_ERROR_MESSAGES: Record<string, string> = {
  bad_score: "AniList does not accept that score",
  login_expired: "Log in to AniList again",
  not_logged_in: "Log in to AniList again",
  update_failed: "AniList did not save the score, try again",
  list_unavailable: "AniList is unavailable, try again",
};

/** A readable message for an error code of the score routes. */
export function scoreErrorMessage(error: string | undefined): string {
  return (error && SCORE_ERROR_MESSAGES[error]) || "Could not save score";
}

/** Whether an error code of the score routes means that logging in again is needed. */
export function isLoginError(error: string | undefined): boolean {
  return error === "login_expired" || error === "not_logged_in";
}
