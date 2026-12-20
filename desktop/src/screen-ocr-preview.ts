import type { ScreenOcrResult } from "./screen-ocr";

export type ScreenOcrPreview = {
  imageRevision: number; sourceText: string; result: ScreenOcrResult;
};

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
