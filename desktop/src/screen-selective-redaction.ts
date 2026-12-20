export type ScreenTextMatch = { start: number; end: number; line: number; column: number };
export type SelectiveRedaction = { source: string; phrase: string; selected: number[]; text: string };
export type ScreenMatchContext = { before: string; match: string; after: string; leadingOmitted: boolean; trailingOmitted: boolean };

function splitsSurrogate(text: string, index: number): boolean {
  return index > 0 && index < text.length && /[\uD800-\uDBFF]/.test(text[index - 1]) && /[\uDC00-\uDFFF]/.test(text[index]);
}

/** Find bounded, non-overlapping, case-sensitive matches in the local review. */
export function screenTextMatches(source: string, phrase: string): ScreenTextMatch[] {
  if (typeof source !== "string" || source.length > 20_000 || typeof phrase !== "string" ||
      phrase.trim().length < 2 || phrase.length > 1000 || /[\u0000-\u001f\u007f]/.test(phrase)) {
    throw new Error("Enter 2–1,000 characters of single-line text to find.");
  }
  const matches: ScreenTextMatch[] = [];
  let cursor = 0;
  while (cursor < source.length) {
    const start = source.indexOf(phrase, cursor);
    if (start < 0) break;
    const end = start + phrase.length;
    cursor = end;
    if (splitsSurrogate(source, start) || splitsSurrogate(source, end)) continue;
    if (matches.length >= 100) throw new Error("More than 100 matches. Use a longer phrase or shorten the review.");
    const prefix = source.slice(0, start);
    matches.push({ start, end, line: prefix.split("\n").length, column: start - prefix.lastIndexOf("\n") });
  }
  return matches;
}

/** Return a small, exact local context for one explicitly requested occurrence. */
export function screenMatchContext(source: string, phrase: string, index: number): ScreenMatchContext {
  const matches = screenTextMatches(source, phrase);
  if (!Number.isSafeInteger(index) || index < 0 || index >= matches.length) {
    throw new Error("Choose an existing occurrence to inspect.");
  }
  const match = matches[index];
  let start = Math.max(0, match.start - 48);
  let end = Math.min(source.length, match.end + 48);
  // Keep the bounded excerpt from splitting a UTF-16 surrogate pair.
  if (splitsSurrogate(source, start)) start += 1;
  if (splitsSurrogate(source, end)) end -= 1;
  return {
    before: source.slice(start, match.start), match: source.slice(match.start, match.end),
    after: source.slice(match.end, end), leadingOmitted: start > 0, trailingOmitted: end < source.length,
  };
}

export function previewSelectiveRedaction(source: string, phrase: string, selected: number[]): SelectiveRedaction {
  const matches = screenTextMatches(source, phrase);
  if (!Array.isArray(selected) || !selected.length || new Set(selected).size !== selected.length ||
      selected.some((index) => !Number.isSafeInteger(index) || index < 0 || index >= matches.length)) {
    throw new Error("Select distinct matching occurrences to redact.");
  }
  const ordered = [...selected].sort((a, b) => a - b);
  let cursor = 0, text = "";
  for (const index of ordered) {
    const match = matches[index];
    text += source.slice(cursor, match.start) + "[REDACTED]";
    cursor = match.end;
  }
  text += source.slice(cursor);
  if (text.length > 20_000) throw new Error("The redacted text exceeds the review limit.");
  return { source, phrase, selected: ordered, text };
}

export function selectiveRedactionMatches(preview: SelectiveRedaction, source: string, phrase: string, selected: number[]): boolean {
  if (preview.source !== source || preview.phrase !== phrase) return false;
  try {
    const current = previewSelectiveRedaction(source, phrase, selected);
    return current.text === preview.text && JSON.stringify(current.selected) === JSON.stringify(preview.selected);
  } catch { return false; }
}
