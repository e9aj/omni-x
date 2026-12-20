import { validateScreenImageDimensions } from "./screen-image-limits";

export const SCREEN_PNG_READBACK_LIMIT = 12_000_000;
const SIGNATURE = [137, 80, 78, 71, 13, 10, 26, 10];
const CRC_TABLE = Uint32Array.from({ length: 256 }, (_, index) => {
  let value = index;
  for (let bit = 0; bit < 8; bit++) value = (value >>> 1) ^ (value & 1 ? 0xedb88320 : 0);
  return value >>> 0;
});

function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (const byte of bytes) crc = CRC_TABLE[(crc ^ byte) & 255] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

/** Accept only the metadata-free, non-interlaced PNG subset produced by export. */
export function inspectScreenPngStructure(bytes: Uint8Array): { width: number; height: number } {
  if (bytes.length < 45 || bytes.length > SCREEN_PNG_READBACK_LIMIT ||
      !SIGNATURE.every((byte, index) => bytes[index] === byte)) throw new Error("Choose a supported reviewed PNG.");
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let offset = 8, chunks = 0, image = false, width = 0, height = 0;
  while (offset < bytes.length) {
    if (++chunks > 4096 || bytes.length - offset < 12) throw new Error("The PNG structure is incomplete.");
    const size = view.getUint32(offset), end = offset + 12 + size;
    if (end > bytes.length) throw new Error("The PNG structure is incomplete.");
    const kind = String.fromCharCode(...bytes.subarray(offset + 4, offset + 8));
    if (crc32(bytes.subarray(offset + 4, end - 4)) !== view.getUint32(end - 4)) throw new Error("The PNG checksum does not match.");
    if (kind === "IHDR" && offset === 8 && size === 13) {
      width = view.getUint32(offset + 8); height = view.getUint32(offset + 12);
      validateScreenImageDimensions(width, height);
      if (bytes[offset + 16] !== 8 || ![2, 6].includes(bytes[offset + 17]) ||
          bytes[offset + 18] || bytes[offset + 19] || bytes[offset + 20]) throw new Error("The PNG format is unsupported.");
    } else if (kind === "IDAT" && width && size > 0) {
      image = true;
    } else if (kind === "IEND" && image && size === 0 && end === bytes.length) {
      return { width, height };
    } else {
      throw new Error("The PNG contains extra metadata or unsupported chunks.");
    }
    offset = end;
  }
  throw new Error("The PNG has no end marker.");
}

export function requireOpaqueScreenPixels(pixels: Uint8ClampedArray): void {
  if (!pixels.length || pixels.length % 4) throw new Error("The PNG pixels could not be checked.");
  for (let index = 3; index < pixels.length; index += 4) {
    if (pixels[index] !== 255) throw new Error("The PNG contains transparent pixels.");
  }
}

async function decodeOpaque(blob: Blob, width: number, height: number): Promise<void> {
  const bitmap = await createImageBitmap(blob);
  try {
    if (bitmap.width !== width || bitmap.height !== height) throw new Error("The decoded PNG dimensions differ.");
    const canvas = document.createElement("canvas"); canvas.width = width; canvas.height = height;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    if (!context) throw new Error("Local PNG verification is unavailable.");
    context.drawImage(bitmap, 0, 0);
    requireOpaqueScreenPixels(context.getImageData(0, 0, width, height).data);
  } finally { bitmap.close(); }
}

/** Read only the user-selected file; no path, network or file writes are involved. */
export async function verifyScreenPngReadback(file: Blob, reference: Blob | null,
  decode: (blob: Blob, width: number, height: number) => Promise<void> = decodeOpaque) {
  if (!file.size || file.size > SCREEN_PNG_READBACK_LIMIT) throw new Error("Choose a PNG of 12 MB or less.");
  const bytes = new Uint8Array(await file.arrayBuffer());
  const dimensions = inspectScreenPngStructure(bytes);
  await decode(file, dimensions.width, dimensions.height);
  let exactMatch: boolean | null = null;
  if (reference) {
    if (!reference.size || reference.size > SCREEN_PNG_READBACK_LIMIT) throw new Error("The prepared PNG is unavailable.");
    const expected = new Uint8Array(await reference.arrayBuffer());
    exactMatch = bytes.length === expected.length && bytes.every((byte, index) => byte === expected[index]);
  }
  return { ...dimensions, bytes: bytes.length, exactMatch };
}
