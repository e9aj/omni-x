export const TRANSCRIPT_CORRECTION_LIMIT = 20_000;
export const TRANSCRIPT_MATCH_LIMIT = 100;

export type TranscriptMatch = { start: number; end: number; context: string };
export type TranscriptCorrection = {
  source: string; search: string; replacement: string; matches: TranscriptMatch[];
};

/** Find literal, case-sensitive, non-overlapping matches without interpreting user input as a pattern. */
export function prepareTranscriptCorrection(source: string, search: string, replacement: string): TranscriptCorrection {
  if (typeof source !== "string" || source.length > TRANSCRIPT_CORRECTION_LIMIT || source.includes("\0") ||
      typeof search !== "string" || !search.trim() || search.length > 200 || /[\u0000-\u001f\u007f]/u.test(search) ||
      typeof replacement !== "string" || replacement.length > 500 || /[\u0000-\u001f\u007f]/u.test(replacement) || search === replacement) {
    throw new Error("Use a transcript of at most 20,000 characters and distinct, single-line correction text.");
  }
  const matches: TranscriptMatch[] = [];
  let start = source.indexOf(search);
  while (start !== -1) {
    if (matches.length >= TRANSCRIPT_MATCH_LIMIT) throw new Error("More than 100 matches. Use a longer search phrase.");
    const end = start + search.length;
    matches.push({ start, end, context: source.slice(Math.max(0, start - 40), Math.min(source.length, end + 40)) });
    start = source.indexOf(search, end);
  }
  return { source, search, replacement, matches };
}

/** Recompute the matches from the current source before applying an explicit selection. */
export function applyTranscriptCorrection(review: TranscriptCorrection, selected: number[], source: string, search: string, replacement: string): string {
  if (!review || review.source !== source || review.search !== search || review.replacement !== replacement) {
    throw new Error("The transcript or correction changed. Find matches again.");
  }
  const fresh = prepareTranscriptCorrection(source, search, replacement);
  if (JSON.stringify(fresh.matches) !== JSON.stringify(review.matches) || !Array.isArray(selected) || !selected.length ||
      selected.length > fresh.matches.length || new Set(selected).size !== selected.length ||
      selected.some(index => !Number.isSafeInteger(index) || index < 0 || index >= fresh.matches.length)) {
    throw new Error("Choose valid current matches before applying corrections.");
  }
  const chosen = new Set(selected);
  let result = "", offset = 0;
  fresh.matches.forEach((match, index) => {
    if (!chosen.has(index)) return;
    result += source.slice(offset, match.start) + replacement;
    offset = match.end;
  });
  result += source.slice(offset);
  if (result.length > TRANSCRIPT_CORRECTION_LIMIT) throw new Error("The corrected transcript exceeds 20,000 characters. Select fewer matches.");
  return result;
}
