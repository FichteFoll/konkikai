export type TrackChoice = {
  id: number;
  label: string;
  lang?: string | null;
  /** Heading the picker shows above the first choice of a run with the same heading. */
  heading?: string;
  /** Further text the filter matches, also shown as a tooltip. */
  detail?: string;
};

/** More entries than this do not fit as buttons. */
const MAX_BUTTONS = 6;

export function usesPicker(choices: readonly TrackChoice[]): boolean {
  return choices.length > MAX_BUTTONS;
}

/** The choices containing every word of the query, ignoring case. */
export function filterChoices(choices: readonly TrackChoice[], query: string): TrackChoice[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return choices.filter(({ label, lang, detail }) => {
    // Words contain no whitespace, so none can match across the line breaks.
    const text = [label, lang, detail].filter(Boolean).join("\n").toLowerCase();
    return words.every((word) => text.includes(word));
  });
}
