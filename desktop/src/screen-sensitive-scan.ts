import { SCREEN_SENSITIVE_CATEGORIES, type ScreenSensitiveCategory, type ScreenTextRedactionPreview } from "./screen-redaction.ts";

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
