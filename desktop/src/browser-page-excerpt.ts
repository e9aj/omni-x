export type BrowserPageSource = { id: string; url: string; text: string };
export type BrowserPageExcerpt = {
  source: BrowserPageSource; start: number; end: number; includeOrigin: boolean; report: string;
};

/** Prepare a local draft from an already approved page. No URL is opened. */
export function previewBrowserPageExcerpt(source: BrowserPageSource, start: number, end: number,
  includeOrigin: boolean): BrowserPageExcerpt {
  if (!source || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(source.id) ||
      typeof source.text !== "string" || !source.text.trim() || source.text.length > 200_100 ||
      typeof source.url !== "string" || source.url.length > 2048 || typeof includeOrigin !== "boolean") {
    throw new Error("The approved page is unavailable for local review.");
  }
  let url: URL;
  try { url = new URL(source.url); } catch { throw new Error("The approved page address is invalid."); }
  if (url.protocol !== "https:" || url.username || url.password) throw new Error("The approved page address is invalid.");
  const display = source.text.replace(/\r\n?/g, "\n");
  const boundary = (position: number) => !(position > 0 && position < display.length &&
    /[\uD800-\uDBFF]/.test(display[position - 1]) && /[\uDC00-\uDFFF]/.test(display[position]));
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end > display.length ||
      start >= end || end - start > 8000 || !boundary(start) || !boundary(end) || !display.slice(start, end).trim()) {
    throw new Error("Select a complete passage of up to 8,000 characters.");
  }
  const text = display.slice(start, end);
  const longest = Math.max(3, ...Array.from(text.matchAll(/`+/g), (match) => match[0].length + 1));
  const fence = "`".repeat(longest);
  const report = `# Reviewed public page excerpt\n\nUntrusted page text reviewed locally. Preparing this draft makes no further page requests.\n${includeOrigin ? `\nSource origin: ${url.origin}\n` : ""}\n${fence}text\n${text}\n${fence}\n`;
  return { source: { ...source }, start, end, includeOrigin, report };
}

export function browserPageExcerptMatches(review: BrowserPageExcerpt, source: BrowserPageSource,
  start: number, end: number, includeOrigin: boolean): boolean {
  if (review.source.id !== source.id || review.source.url !== source.url || review.source.text !== source.text ||
      review.start !== start || review.end !== end || review.includeOrigin !== includeOrigin) return false;
  try { return previewBrowserPageExcerpt(source, start, end, includeOrigin).report === review.report; }
  catch { return false; }
}
