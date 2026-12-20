import { screenPassageDisplayText, type ScreenTextPassageRange } from "./screen-text-excerpt";

export type ScreenMultiRedaction = { source: string; ranges: ScreenTextPassageRange[]; text: string };

/** Map textarea offsets back to the original line endings without splitting Unicode characters. */
export function previewScreenMultiRedaction(source: string, ranges: ScreenTextPassageRange[]): ScreenMultiRedaction {
  const display = screenPassageDisplayText(source);
  const boundary = (position: number) => !(position > 0 && position < display.length &&
    /[\uD800-\uDBFF]/.test(display[position - 1]) && /[\uDC00-\uDFFF]/.test(display[position]));
  if (!Array.isArray(ranges) || !ranges.length || ranges.length > 10 ||
      ranges.some((range) => !range || Object.keys(range).sort().join(",") !== "end,start" ||
        !Number.isSafeInteger(range.start) || !Number.isSafeInteger(range.end) ||
        range.start < 0 || range.end > display.length || range.start >= range.end ||
        !boundary(range.start) || !boundary(range.end) || !display.slice(range.start, range.end).trim()) ||
      ranges.reduce((total, range) => total + range.end - range.start, 0) > 8000) {
    throw new Error("Select up to ten whole text ranges totalling 8,000 characters.");
  }
  const ordered = ranges.map((range) => ({ ...range })).sort((a, b) => a.start - b.start);
  if (ordered.some((range, index) => index > 0 && ordered[index - 1].end > range.start)) {
    throw new Error("Redaction ranges must not overlap.");
  }
  const offsets = [0];
  for (let index = 0; index < source.length;) {
    index += source[index] === "\r" && source[index + 1] === "\n" ? 2 : 1;
    offsets.push(index);
  }
  let cursor = 0;
  let text = "";
  for (const range of ordered) {
    text += source.slice(cursor, offsets[range.start]) + "[REDACTED]";
    cursor = offsets[range.end];
  }
  text += source.slice(cursor);
  if (text.length > 20_000) throw new Error("Redaction would exceed the screenshot text limit.");
  return { source, ranges: ordered, text };
}

export function screenMultiRedactionMatches(preview: ScreenMultiRedaction, source: string, ranges: ScreenTextPassageRange[]): boolean {
  if (preview.source !== source) return false;
  try {
    const fresh = previewScreenMultiRedaction(source, ranges);
    return fresh.text === preview.text && JSON.stringify(fresh.ranges) === JSON.stringify(preview.ranges);
  } catch { return false; }
}
