import type { PixelCrop } from "./screen-crop";
import { redactScreenImageRegions } from "./screen-image-redaction";
import { inspectScreenPngStructure, requireOpaqueScreenPixels, SCREEN_PNG_READBACK_LIMIT } from "./screen-png-readback";
import { checkedScreenPixelRegions, countScreenBlackPixels, decodeScreenPngPixels } from "./screen-png-region-check";
import { stripScreenPngMetadata } from "./screen-png-export";

async function encodePixels(pixels: Uint8ClampedArray, width: number, height: number): Promise<Blob> {
  const canvas = document.createElement("canvas");
  canvas.width = width; canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Local PNG encoding is unavailable.");
  const image = context.createImageData(width, height);
  image.data.set(pixels); context.putImageData(image, 0, 0);
  const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/png"));
  if (!blob) throw new Error("Local PNG encoding is unavailable.");
  return stripScreenPngMetadata(blob);
}

/** Create and verify a new opaque PNG. The source is never modified or saved. */
export async function preparePreciseScreenRedaction(source: Blob, regions: PixelCrop[],
  decode: (blob: Blob, width: number, height: number) => Promise<Uint8ClampedArray> = decodeScreenPngPixels,
  encode: (pixels: Uint8ClampedArray, width: number, height: number) => Promise<Blob> = encodePixels) {
  if (!source.size || source.size > SCREEN_PNG_READBACK_LIMIT) throw new Error("Choose a reviewed PNG of 12 MB or less.");
  const dimensions = inspectScreenPngStructure(new Uint8Array(await source.arrayBuffer()));
  const { width, height } = dimensions;
  const checked = checkedScreenPixelRegions(regions, width, height);
  const pixels = redactScreenImageRegions(await decode(source, width, height), width, height, checked);
  // Flatten any remaining transparent pixels onto white before exporting.
  for (let i = 0; i < pixels.length; i += 4) {
    const alpha = pixels[i + 3] / 255;
    for (let channel = 0; channel < 3; channel++) pixels[i + channel] = Math.round(pixels[i + channel] * alpha + 255 * (1 - alpha));
    pixels[i + 3] = 255;
  }
  const blob = await encode(pixels, width, height);
  if (!blob.size || blob.size > SCREEN_PNG_READBACK_LIMIT) throw new Error("The prepared PNG exceeds the local limit.");
  const output = inspectScreenPngStructure(new Uint8Array(await blob.arrayBuffer()));
  if (output.width !== width || output.height !== height) throw new Error("The prepared PNG dimensions changed.");
  const verified = await decode(blob, width, height);
  requireOpaqueScreenPixels(verified);
  if (verified.length !== pixels.length || verified.some((value, index) => value !== pixels[index])) {
    throw new Error("The prepared PNG pixels could not be verified.");
  }
  if (countScreenBlackPixels(verified, width, height, checked).some(item => item.black !== item.total)) {
    throw new Error("The selected regions could not be verified as opaque black.");
  }
  return { blob, width, height, regions: checked };
}
