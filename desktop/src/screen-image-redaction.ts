import type { PixelCrop } from "./screen-crop";

/** Opaque local pixel replacement; never carries the covered source pixels into the output. */
export function redactScreenImagePixels(source: Uint8ClampedArray, width: number, height: number, region: PixelCrop): Uint8ClampedArray {
  if (!(source instanceof Uint8ClampedArray) || !Number.isSafeInteger(width) || !Number.isSafeInteger(height) ||
      width < 1 || height < 1 || width * height > 2_000_000 || source.length !== width * height * 4 ||
      !region || Object.values(region).some((value) => !Number.isSafeInteger(value)) ||
      region.left < 0 || region.top < 0 || region.width < 1 || region.height < 1 ||
      region.left + region.width > width || region.top + region.height > height) {
    throw new Error("The screenshot redaction region is invalid.");
  }
  const result = new Uint8ClampedArray(source);
  for (let y = region.top; y < region.top + region.height; y++) {
    for (let x = region.left; x < region.left + region.width; x++) {
      const position = (y * width + x) * 4;
      result[position] = 0;
      result[position + 1] = 0;
      result[position + 2] = 0;
      result[position + 3] = 255;
    }
  }
  return result;
}
