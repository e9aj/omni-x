export const MAX_SCREEN_EXCERPT_LINES = 200;

export type ScreenTextExcerpt = { source: string; indices: number[]; text: string };

export function screenExcerptLines(source: string): string[] {
  if (typeof source !== "string" || source.length > 20_000) throw new Error("Screenshot text exceeds the review limit.");
  const lines = source.split("\n");
  if (lines.length > MAX_SCREEN_EXCERPT_LINES) throw new Error("This review has more than 200 lines. Shorten it manually before selecting lines.");
  return lines;
}

/** Preserve selected line contents and source order. No text is inferred or sent. */
export function previewScreenTextExcerpt(source: string, indices: number[]): ScreenTextExcerpt {
  const lines = screenExcerptLines(source);
  if (!Array.isArray(indices) || !indices.length || indices.some((index) => !Number.isSafeInteger(index) || index < 0 || index >= lines.length) ||
      new Set(indices).size !== indices.length) throw new Error("Select valid, distinct screenshot text lines.");
  const ordered = [...indices].sort((a, b) => a - b);
  const text = ordered.map((index) => lines[index]).join("\n");
  if (!text.trim()) throw new Error("Select at least one line containing text.");
  return { source, indices: ordered, text };
}

export function screenTextExcerptMatches(preview: ScreenTextExcerpt, source: string, indices: number[]): boolean {
  if (preview.source !== source) return false;
  try {
    const current = previewScreenTextExcerpt(source, indices);
    return preview.text === current.text && JSON.stringify(preview.indices) === JSON.stringify(current.indices);
  } catch { return false; }
}
