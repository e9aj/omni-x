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
