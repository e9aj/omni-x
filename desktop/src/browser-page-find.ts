export type BrowserPageMatch = { start: number; end: number };

/** Find literal text in the same LF-normalised representation shown in the editor. */
export function findBrowserPageText(text: string, query: string): { matches: BrowserPageMatch[]; limited: boolean } {
  if (typeof text !== "string" || text.length > 200_100 || typeof query !== "string" || query.length > 200) {
    throw new Error("Page text or search exceeds the local limit.");
  }
  const display = text.replace(/\r\n?/g, "\n");
  if (!query.trim()) return { matches: [], limited: false };
  const literal = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const pattern = new RegExp(literal, "giu");
  const matches: BrowserPageMatch[] = [];
  for (const match of display.matchAll(pattern)) {
    if (matches.length === 1000) return { matches, limited: true };
    matches.push({ start: match.index!, end: match.index! + match[0].length });
  }
  return { matches, limited: false };
}
