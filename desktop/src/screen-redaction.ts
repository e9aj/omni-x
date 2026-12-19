export function redactScreenTextSelection(text: string, start: number, end: number): string {
  if (typeof text !== "string" || text.length > 20_000 ||
      !Number.isSafeInteger(start) || !Number.isSafeInteger(end) ||
      start < 0 || end > text.length || start >= end) {
    throw new Error("Select text in the screenshot review before redacting.");
  }
  const redacted = text.slice(0, start) + "[REDACTED]" + text.slice(end);
  if (redacted.length > 20_000) throw new Error("Redaction would exceed the screenshot text limit; shorten the draft first.");
  return redacted;
}

export type ScreenTextRedactionPreview = {
  sourceText: string;
  imageUrl: string;
  imageRevision: number;
  redactedText: string;
  matches: number;
  kind?: "suggested";
};

export const SCREEN_SENSITIVE_CATEGORIES = ["email", "credential", "token"] as const;
export type ScreenSensitiveCategory = typeof SCREEN_SENSITIVE_CATEGORIES[number];

const SENSITIVE_PATTERNS: Record<ScreenSensitiveCategory, RegExp> = {
  email: /[A-Z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Z0-9](?:[A-Z0-9.-]{0,251}[A-Z0-9])?\.[A-Z]{2,63}\b/gi,
  credential: /\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*[^\s,;]+|\bbearer\s+[A-Z0-9._~+/-]{12,}/gi,
  token: /\b(?:sk-[A-Z0-9_-]{16,}|gh[pousr]_[A-Z0-9]{20,})\b/gi,
};

/** Heuristic counts only. No image, text or matching value leaves the local view. */
export function scanScreenSensitiveText(text: string): Record<ScreenSensitiveCategory, number> {
  if (typeof text !== "string" || text.length > 20_000) throw new Error("Screenshot text exceeds the review limit.");
  return Object.fromEntries(SCREEN_SENSITIVE_CATEGORIES.map((category) =>
    [category, Array.from(text.matchAll(SENSITIVE_PATTERNS[category])).length])) as Record<ScreenSensitiveCategory, number>;
}

/** Prepare selected heuristic matches for explicit review without changing the source. */
export function previewSuggestedScreenTextRedactions(text: string, categories: ScreenSensitiveCategory[],
  imageUrl: string, imageRevision: number): ScreenTextRedactionPreview {
  if (typeof text !== "string" || text.length > 20_000 || !imageUrl || !Number.isSafeInteger(imageRevision) || imageRevision < 0 ||
      !Array.isArray(categories) || !categories.length || categories.some((category) => !SCREEN_SENSITIVE_CATEGORIES.includes(category))) {
    throw new Error("Select sensitive-text categories for review.");
  }
  const ranges: Array<{ start: number; end: number }> = [];
  for (const category of new Set(categories)) {
    for (const match of text.matchAll(SENSITIVE_PATTERNS[category])) {
      if (ranges.length >= 100) throw new Error("More than 100 possible matches were found. Review a smaller text selection manually.");
      ranges.push({ start: match.index!, end: match.index! + match[0].length });
    }
  }
  if (!ranges.length) throw new Error("No possible matches were found in the selected categories.");
  ranges.sort((a, b) => a.start - b.start || b.end - a.end);
  const merged: typeof ranges = [];
  for (const range of ranges) {
    const last = merged.at(-1);
    if (last && range.start <= last.end) last.end = Math.max(last.end, range.end);
    else merged.push({ ...range });
  }
  let cursor = 0;
  let redactedText = "";
  for (const range of merged) {
    redactedText += text.slice(cursor, range.start) + "[REDACTED]";
    cursor = range.end;
  }
  redactedText += text.slice(cursor);
  if (redactedText.length > 20_000) throw new Error("The redaction exceeds the review limit.");
  return { sourceText: text, imageUrl, imageRevision, redactedText, matches: merged.length, kind: "suggested" };
}

/** Prepare a local, exact-case replacement; only Apply may change the review. */
export function previewAllScreenTextRedactions(text: string, start: number, end: number,
                                               imageUrl: string, imageRevision: number): ScreenTextRedactionPreview {
  if (typeof text !== "string" || text.length > 20_000 || !imageUrl ||
      !Number.isSafeInteger(imageRevision) || imageRevision < 0 ||
      !Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end > text.length || start >= end) {
    throw new Error("Select text in the screenshot review before previewing all redactions.");
  }
  const selected = text.slice(start, end);
  if (selected.trim().length < 2 || selected.length > 1_000 ||
      /[\uD800-\uDBFF]$/.test(text.slice(0, start)) || /^[\uDC00-\uDFFF]/.test(text.slice(end))) {
    throw new Error("Select 2–1,000 whole characters for exact-match redaction.");
  }
  const pieces: string[] = [];
  let cursor = 0;
  let matches = 0;
  for (let next = text.indexOf(selected, cursor); next >= 0; next = text.indexOf(selected, cursor)) {
    if (++matches > 100) throw new Error("More than 100 exact matches were found. Use a narrower selection.");
    pieces.push(text.slice(cursor, next), "[REDACTED]");
    cursor = next + selected.length;
  }
  pieces.push(text.slice(cursor));
  const redactedText = pieces.join("");
  if (!matches || redactedText.length > 20_000) throw new Error("The exact-match redaction exceeds the review limit.");
  return { sourceText: text, imageUrl, imageRevision, redactedText, matches };
}

export function screenTextRedactionPreviewMatches(preview: ScreenTextRedactionPreview, text: string,
                                                   imageUrl: string, imageRevision: number): boolean {
  return preview.sourceText === text && preview.imageUrl === imageUrl && preview.imageRevision === imageRevision &&
    Number.isSafeInteger(preview.matches) && preview.matches >= 1 && preview.matches <= 100 &&
    typeof preview.redactedText === "string" && preview.redactedText.length <= 20_000;
}
