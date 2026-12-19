const MAX_PNG_BYTES = 12_000_000;
const MAX_PIXELS = 2_000_000;
const SIGNATURE = [137, 80, 78, 71, 13, 10, 26, 10];

export type ScreenExportSource = { blob: Blob; revision: number; width: number; height: number };
export function screenExportSourceMatches(review: ScreenExportSource, current: ScreenExportSource | null): boolean {
  return !!current && review.blob === current.blob && review.revision === current.revision &&
    review.width === current.width && review.height === current.height;
}

/** Remove ancillary chunks from a locally re-encoded canvas PNG. */
export async function stripScreenPngMetadata(png: Blob): Promise<Blob> {
  if (!png.size || png.size > MAX_PNG_BYTES) throw new Error("The reviewed PNG exceeds the local export limit.");
  const bytes = new Uint8Array(await png.arrayBuffer());
  if (!SIGNATURE.every((byte, index) => bytes[index] === byte)) throw new Error("The reviewed image is not a PNG.");
  const view = new DataView(bytes.buffer);
  const chunks: ArrayBuffer[] = [bytes.slice(0, 8).buffer];
  let offset = 8, header = false, image = false;
  while (offset < bytes.length) {
    if (bytes.length - offset < 12) throw new Error("The reviewed PNG is incomplete.");
    const size = view.getUint32(offset);
    const end = offset + 12 + size;
    if (end > bytes.length) throw new Error("The reviewed PNG is incomplete.");
    const kind = String.fromCharCode(...bytes.subarray(offset + 4, offset + 8));
    if (kind === "IHDR") {
      if (header || offset !== 8 || size !== 13) throw new Error("The reviewed PNG header is invalid.");
      const width = view.getUint32(offset + 8), height = view.getUint32(offset + 12);
      if (!width || !height || width * height > MAX_PIXELS || bytes[offset + 16] !== 8 ||
          ![2, 6].includes(bytes[offset + 17]) || bytes[offset + 18] || bytes[offset + 19] || bytes[offset + 20]) {
        throw new Error("The reviewed PNG format is unsupported.");
      }
      header = true;
      chunks.push(bytes.slice(offset, end).buffer);
    } else if (kind === "IDAT" && header && size > 0) {
      image = true;
      chunks.push(bytes.slice(offset, end).buffer);
    } else if (kind === "IEND" && header && image && size === 0 && end === bytes.length) {
      chunks.push(bytes.slice(offset, end).buffer);
      return new Blob(chunks, { type: "image/png" });
    } else if (!header || !/^[a-z][A-Za-z]{3}$/.test(kind)) {
      throw new Error("The reviewed PNG contains unsupported chunks.");
    }
    offset = end;
  }
  throw new Error("The reviewed PNG has no end marker.");
}

/** Render into a new opaque canvas so source metadata and transparent pixels cannot be exported. */
export async function encodeReviewedScreenPng(source: ScreenExportSource): Promise<Blob> {
  const { width, height, blob } = source;
  if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1 ||
      width * height > MAX_PIXELS || blob.size > 8_000_000) throw new Error("The reviewed screenshot exceeds local limits.");
  const bitmap = await createImageBitmap(blob);
  try {
    if (bitmap.width !== width || bitmap.height !== height) throw new Error("The reviewed image dimensions changed.");
    const canvas = document.createElement("canvas");
    canvas.width = width; canvas.height = height;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Local PNG export is unavailable.");
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, width, height);
    context.drawImage(bitmap, 0, 0);
    const encoded = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/png"));
    if (!encoded) throw new Error("The reviewed image could not be encoded.");
    return await stripScreenPngMetadata(encoded);
  } finally { bitmap.close(); }
}
