import type { PixelCrop } from "./screen-crop";

/** Opaque local replacement. Validate every region before copying any pixels. */
export function redactScreenImageRegions(source: Uint8ClampedArray, width: number, height: number, regions: PixelCrop[]): Uint8ClampedArray {
  if (!(source instanceof Uint8ClampedArray) || !Number.isSafeInteger(width) || !Number.isSafeInteger(height) ||
      width < 1 || height < 1 || width * height > 2_000_000 || source.length !== width * height * 4 ||
      !Array.isArray(regions) || regions.length < 1 || regions.length > 8 ||
      regions.some((region) => !region || Object.keys(region).sort().join(",") !== "height,left,top,width" ||
        Object.values(region).some((value) => !Number.isSafeInteger(value)) ||
        region.left < 0 || region.top < 0 || region.width < 1 || region.height < 1 ||
        region.left + region.width > width || region.top + region.height > height)) {
    throw new Error("The screenshot redaction regions are invalid.");
  }
  const result = new Uint8ClampedArray(source);
  for (const region of regions) {
    for (let y = region.top; y < region.top + region.height; y++) {
      const start = (y * width + region.left) * 4;
      const end = start + region.width * 4;
      result.fill(0, start, end);
      for (let position = start + 3; position < end; position += 4) result[position] = 255;
    }
  }
  return result;
}

export function redactScreenImagePixels(source: Uint8ClampedArray, width: number, height: number, region: PixelCrop): Uint8ClampedArray {
  return redactScreenImageRegions(source, width, height, [region]);
}
