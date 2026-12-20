import { MAX_SCREEN_IMAGE_FILE_BYTES, screenImageHeaderDimensions, validateScreenImageDimensions,
  validateSelectedScreenImage } from "./screen-image-input";

export type PreparedScreenFile = { blob: Blob; width: number; height: number };
export type ScreenFileReviewContext = { revision: number; text: string };

/** A preview may only replace the exact review against which it was selected. */
export function matchesScreenFileReview(expected: ScreenFileReviewContext, current: ScreenFileReviewContext): boolean {
  return Number.isSafeInteger(expected.revision) && expected.revision >= 0 &&
    expected.revision === current.revision && typeof expected.text === "string" && expected.text.length <= 20_000 &&
    expected.text === current.text;
}

async function encodeScreenFile(file: Blob): Promise<PreparedScreenFile> {
  const bitmap = await createImageBitmap(file);
  try {
    const { width, height } = bitmap;
    validateScreenImageDimensions(width, height);
    const canvas = document.createElement("canvas");
    canvas.width = width; canvas.height = height;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Local image preview is unavailable.");
    context.drawImage(bitmap, 0, 0);
    const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/png"));
    if (!blob) throw new Error("Local image preview could not be encoded.");
    return { blob, width, height };
  } finally { bitmap.close(); }
}

/** Decode a deliberately selected local file and strip its original metadata through PNG rendering. */
export async function prepareScreenFile(file: Blob,
  encode: (file: Blob) => Promise<PreparedScreenFile> = encodeScreenFile): Promise<PreparedScreenFile> {
  if (!file.size || file.size > MAX_SCREEN_IMAGE_FILE_BYTES) throw new Error("Choose an image of 8 MB or less.");
  const header = new Uint8Array(await file.slice(0, 65_536).arrayBuffer());
  const type = validateSelectedScreenImage(header, file.size, file.type);
  screenImageHeaderDimensions(header, type);
  const result = await encode(file);
  validateScreenImageDimensions(result.width, result.height);
  if (!(result.blob instanceof Blob) || result.blob.type !== "image/png" || !result.blob.size || result.blob.size > 12_000_000) {
    throw new Error("The local PNG preview is unavailable.");
  }
  return result;
}
