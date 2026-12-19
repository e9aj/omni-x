export const MAX_SCREEN_EXCERPT_LINES = 200;

export type ScreenTextExcerpt = { source: string; indices: number[]; text: string };
export type ScreenTextPassageRange = { start: number; end: number };
export type ScreenTextPassages = { source: string; ranges: ScreenTextPassageRange[]; text: string };

/** Textarea selection offsets use LF-normalised UTF-16 text. */
export function screenPassageDisplayText(source: string): string {
  if (typeof source !== "string" || source.length > 20_000) throw new Error("Screenshot text exceeds the review limit.");
  return source.replace(/\r\n?/g, "\n");
}

/** Keep exact selected passages in source order, inserting a newline across gaps. */
export function previewScreenTextPassages(source: string, ranges: ScreenTextPassageRange[]): ScreenTextPassages {
  const display = screenPassageDisplayText(source);
  const boundary = (position: number) => !(position > 0 && position < display.length &&
    /[\uD800-\uDBFF]/.test(display[position - 1]) && /[\uDC00-\uDFFF]/.test(display[position]));
  if (!Array.isArray(ranges) || !ranges.length || ranges.length > 10 ||
      ranges.some((range) => !range || Object.keys(range).sort().join(",") !== "end,start" ||
        !Number.isSafeInteger(range.start) || !Number.isSafeInteger(range.end) ||
        range.start < 0 || range.end > display.length || range.start >= range.end ||
        !boundary(range.start) || !boundary(range.end) || !display.slice(range.start, range.end).trim()) ||
      ranges.reduce((total, range) => total + range.end - range.start, 0) > 8_000) {
    throw new Error("Select up to ten complete text passages totalling 8,000 characters.");
  }
  const ordered = ranges.map((range) => ({ ...range })).sort((a, b) => a.start - b.start);
  if (ordered.some((range, index) => index > 0 && ordered[index - 1].end > range.start)) {
    throw new Error("Selected passages must not overlap.");
  }
  const text = ordered.map((range, index) =>
    (index && ordered[index - 1].end !== range.start ? "\n" : "") + display.slice(range.start, range.end)).join("");
  return { source, ranges: ordered, text };
}

export function screenTextPassagesMatch(preview: ScreenTextPassages, source: string, ranges: ScreenTextPassageRange[]): boolean {
  if (preview.source !== source) return false;
  try {
    const current = previewScreenTextPassages(source, ranges);
    return preview.text === current.text && JSON.stringify(preview.ranges) === JSON.stringify(current.ranges);
  } catch { return false; }
}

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
