import type { ScreenOcrResult } from "./screen-ocr";
import { compareRecoveredScreenText, mergeRecoveredScreenText } from "./screen-recovered-merge";

export type ScreenOcrPreview = {
  imageRevision: number; sourceText: string; result: ScreenOcrResult;
};
export type ScreenOcrSelection = { indices: number[]; text: string };

export function prepareScreenOcrPreview(imageRevision: number, sourceText: string, result: ScreenOcrResult): ScreenOcrPreview | null {
  if (!Number.isSafeInteger(imageRevision) || imageRevision < 1 || sourceText.length > 20_000 ||
      result.text.length > 20_000) throw new Error("Invalid local OCR preview.");
  if (!result.text.trim() || result.text === sourceText) return null;
  return { imageRevision, sourceText, result };
}

export function matchesScreenOcrPreview(preview: ScreenOcrPreview | null, imageRevision: number, sourceText: string): preview is ScreenOcrPreview {
  return !!preview && preview.imageRevision === imageRevision && preview.sourceText === sourceText;
}

export function applyReviewedScreenOcr(preview: ScreenOcrPreview | null, imageRevision: number, sourceText: string): string {
  if (!matchesScreenOcrPreview(preview, imageRevision, sourceText)) throw new Error("The screenshot or text review changed. Read the text again.");
  return preview.result.text;
}

/** Recompute selected OCR changes against the exact current image and text review. */
export function applySelectedScreenOcr(preview: ScreenOcrPreview | null, imageRevision: number, sourceText: string,
  selection: ScreenOcrSelection): string {
  const proposed = applyReviewedScreenOcr(preview, imageRevision, sourceText);
  const comparison = compareRecoveredScreenText(sourceText, proposed);
  const merged = mergeRecoveredScreenText(comparison, sourceText, proposed, selection.indices);
  if (merged !== selection.text) throw new Error("The selected OCR changes changed. Compare again.");
  return merged;
}
