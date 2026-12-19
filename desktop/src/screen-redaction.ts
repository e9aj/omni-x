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
