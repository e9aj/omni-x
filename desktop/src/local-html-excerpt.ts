import { parseLocalHtmlReview, type LocalHtmlReview } from "./local-html-review";

export type LocalHtmlExcerpt = {
  sourceSha256: string; sourceText: string; textLimited: boolean; start: number; end: number; report: string;
};

/** Prepare an inert draft from the reviewed snapshot without reopening the file. */
export function previewLocalHtmlExcerpt(source: LocalHtmlReview, start: number, end: number): LocalHtmlExcerpt {
  parseLocalHtmlReview(source);
  const display = source.text.replace(/\r\n?/g, "\n");
  const boundary = (position: number) => !(position > 0 && position < display.length &&
    /[\uD800-\uDBFF]/.test(display[position - 1]) && /[\uDC00-\uDFFF]/.test(display[position]));
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end > display.length ||
      start >= end || end - start > 8000 || !boundary(start) || !boundary(end) || !display.slice(start, end).trim()) {
    throw new Error("Select a complete passage of up to 8,000 characters.");
  }
  const text = display.slice(start, end);
  const fence = "`".repeat(Math.max(3, ...Array.from(text.matchAll(/`+/g), (match) => match[0].length + 1)));
  const report = `# Reviewed local HTML excerpt\n\nUntrusted text from a local review snapshot. No page was opened or executed.\n${source.text_limited ? "\nThe reviewed text was limited.\n" : ""}\n${fence}text\n${text}\n${fence}\n`;
  return { sourceSha256: source.source_sha256, sourceText: source.text, textLimited: source.text_limited, start, end, report };
}

export function localHtmlExcerptMatches(excerpt: LocalHtmlExcerpt, source: LocalHtmlReview, start: number, end: number): boolean {
  if (excerpt.sourceSha256 !== source.source_sha256 || excerpt.sourceText !== source.text ||
      excerpt.textLimited !== source.text_limited || excerpt.start !== start || excerpt.end !== end) return false;
  try { return previewLocalHtmlExcerpt(source, start, end).report === excerpt.report; }
  catch { return false; }
}
