export const MAX_SCREEN_IMAGE_FILE_BYTES = 8_000_000;

export function validateScreenImageDimensions(width: number, height: number): void {
  if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1 || width * height > 2_000_000) {
    throw new Error("Screenshot exceeds the 2 MP local review limit.");
  }
}

