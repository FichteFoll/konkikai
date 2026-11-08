export type PercentFieldResult = { ok: true; value: string } | { ok: false; error: string };

/** A percentage setting: an integer from 1 to 100, or empty for the server default. */
export function parsePercentField(raw: string): PercentFieldResult {
  const s = raw.trim();
  if (!s) return { ok: true, value: "" };
  const n = Number(s);
  if (!/^\d+$/.test(s) || n < 1 || n > 100) {
    return { ok: false, error: "Enter a whole number from 1 to 100" };
  }
  return { ok: true, value: String(n) };
}
