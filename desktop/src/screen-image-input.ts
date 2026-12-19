export const MAX_SCREEN_IMAGE_FILE_BYTES = 8_000_000;

export function validateSelectedScreenImage(bytes: Uint8Array, size: number, declaredType: string): "image/png" | "image/jpeg" | "image/webp" {
  if (!Number.isSafeInteger(size) || size < 1 || size > MAX_SCREEN_IMAGE_FILE_BYTES) {
    throw new Error("Choose an image of 8 MB or less.");
  }
  const png = bytes.length >= 8 && [137, 80, 78, 71, 13, 10, 26, 10].every((byte, index) => bytes[index] === byte);
  const jpeg = bytes.length >= 3 && bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255;
  const webp = bytes.length >= 12 &&
    [82, 73, 70, 70].every((byte, index) => bytes[index] === byte) &&
    [87, 69, 66, 80].every((byte, index) => bytes[index + 8] === byte);
  const detected = png ? "image/png" : jpeg ? "image/jpeg" : webp ? "image/webp" : null;
  if (!detected || (declaredType && declaredType !== detected)) {
    throw new Error("Choose a PNG, JPEG or WebP screenshot.");
  }
  return detected;
}

export function validateScreenImageDimensions(width: number, height: number): void {
  if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1 || width * height > 2_000_000) {
    throw new Error("Screenshot exceeds the 2 MP local review limit.");
  }
}

export function screenImageHeaderDimensions(bytes: Uint8Array, type: "image/png" | "image/jpeg" | "image/webp"): { width: number; height: number } {
  let width = 0;
  let height = 0;
  if (type === "image/png") {
    if (bytes.length < 24 || String.fromCharCode(...bytes.subarray(12, 16)) !== "IHDR") throw new Error("Screenshot image header is incomplete.");
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    width = view.getUint32(16);
    height = view.getUint32(20);
  } else if (type === "image/jpeg") {
    let offset = 2;
    while (offset + 4 < bytes.length) {
      if (bytes[offset++] !== 255) break;
      while (bytes[offset] === 255) offset++;
      const marker = bytes[offset++];
      if (marker === 0xd8 || marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) continue;
      if (marker === 0xd9 || marker === 0xda || offset + 2 > bytes.length) break;
      const length = (bytes[offset] << 8) | bytes[offset + 1];
      if (length < 2 || offset + length > bytes.length) break;
      if ([0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf].includes(marker)) {
        if (length < 7) break;
        height = (bytes[offset + 3] << 8) | bytes[offset + 4];
        width = (bytes[offset + 5] << 8) | bytes[offset + 6];
        break;
      }
      offset += length;
    }
  } else {
    if (bytes.length < 30) throw new Error("Screenshot image header is incomplete.");
    const format = String.fromCharCode(...bytes.subarray(12, 16));
    if (format === "VP8X") {
      if (bytes[20] & 0x02) throw new Error("Animated images cannot be reviewed as screenshots.");
      width = 1 + bytes[24] + (bytes[25] << 8) + (bytes[26] << 16);
      height = 1 + bytes[27] + (bytes[28] << 8) + (bytes[29] << 16);
    } else if (format === "VP8L" && bytes[20] === 0x2f) {
      width = 1 + bytes[21] + ((bytes[22] & 0x3f) << 8);
      height = 1 + (bytes[22] >> 6) + (bytes[23] << 2) + ((bytes[24] & 0x0f) << 10);
    } else if (format === "VP8 " && bytes[23] === 0x9d && bytes[24] === 0x01 && bytes[25] === 0x2a) {
      width = (bytes[26] | (bytes[27] << 8)) & 0x3fff;
      height = (bytes[28] | (bytes[29] << 8)) & 0x3fff;
    }
  }
  if (!width || !height) throw new Error("Screenshot image header is incomplete.");
  validateScreenImageDimensions(width, height);
  return { width, height };
}

export function safeScreenImageInputError(error: unknown): string {
  const message = error instanceof Error ? error.message : "";
  return [
    "Choose an image of 8 MB or less.",
    "Choose a PNG, JPEG or WebP screenshot.",
    "Screenshot image header is incomplete.",
    "Animated images cannot be reviewed as screenshots.",
    "Screenshot exceeds the 2 MP local review limit.",
  ].includes(message) ? message : "The selected image could not be decoded locally.";
}
