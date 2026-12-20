import type { PixelCrop } from "./screen-crop";
import { inspectScreenPngStructure, SCREEN_PNG_READBACK_LIMIT } from "./screen-png-readback";
import { validateScreenImageDimensions } from "./screen-image-limits";

export type ScreenRegionPixelResult = { region: PixelCrop; black: number; total: number };

export function parseScreenPixelFields(fields: Record<keyof PixelCrop, string>): PixelCrop {
  if (!fields || Object.keys(fields).sort().join(",") !== "height,left,top,width" ||
      Object.values(fields).some(value => typeof value !== "string" || !/^(0|[1-9]\d*)$/.test(value))) {
    throw new Error("Enter whole-pixel coordinates.");
  }
  const region = { left: Number(fields.left), top: Number(fields.top), width: Number(fields.width), height: Number(fields.height) };
  if (!Object.values(region).every(Number.isSafeInteger)) throw new Error("Enter whole-pixel coordinates.");
  return region;
}

export function checkedScreenPixelRegions(regions: PixelCrop[], width: number, height: number): PixelCrop[] {
  validateScreenImageDimensions(width, height);
  if (!Array.isArray(regions) || regions.length < 1 || regions.length > 8 || regions.some(region =>
    !region || Object.keys(region).sort().join(",") !== "height,left,top,width" ||
    !Object.values(region).every(Number.isSafeInteger) || region.left < 0 || region.top < 0 ||
    region.width < 1 || region.height < 1 || region.left + region.width > width || region.top + region.height > height)) {
    throw new Error("Select one to eight whole-pixel regions within the PNG.");
  }
  if (new Set(regions.map(region => JSON.stringify([region.left, region.top, region.width, region.height]))).size !== regions.length) {
    throw new Error("Select distinct regions.");
  }
  return regions.map(region => ({ ...region }));
}

/** Count exact opaque black pixels in each user-selected region. */
export function countScreenBlackPixels(pixels: Uint8ClampedArray, width: number, height: number, regions: PixelCrop[]): ScreenRegionPixelResult[] {
  const checked = checkedScreenPixelRegions(regions, width, height);
  if (!(pixels instanceof Uint8ClampedArray) || pixels.length !== width * height * 4) throw new Error("PNG pixels could not be checked.");
  return checked.map(region => {
    let black = 0;
    for (let y = region.top; y < region.top + region.height; y++) {
      for (let x = region.left; x < region.left + region.width; x++) {
        const i = (y * width + x) * 4;
        if (pixels[i] === 0 && pixels[i + 1] === 0 && pixels[i + 2] === 0 && pixels[i + 3] === 255) black++;
      }
    }
    return { region, black, total: region.width * region.height };
  });
}

export async function decodeScreenPngPixels(blob: Blob, width: number, height: number): Promise<Uint8ClampedArray> {
  const bitmap = await createImageBitmap(blob);
  try {
    if (bitmap.width !== width || bitmap.height !== height) throw new Error("The decoded PNG dimensions differ.");
    const canvas = document.createElement("canvas"); canvas.width = width; canvas.height = height;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    if (!context) throw new Error("Local PNG pixel checking is unavailable.");
    context.drawImage(bitmap, 0, 0);
    return context.getImageData(0, 0, width, height).data;
  } finally { bitmap.close(); }
}

/** Read a user-selected PNG locally. No file writes or network requests. */
export async function checkScreenPngRegions(blob: Blob, regions: PixelCrop[],
  decode: (blob: Blob, width: number, height: number) => Promise<Uint8ClampedArray> = decodeScreenPngPixels) {
  if (!blob.size || blob.size > SCREEN_PNG_READBACK_LIMIT) throw new Error("Choose a PNG of 12 MB or less.");
  const bytes = new Uint8Array(await blob.arrayBuffer());
  const { width, height } = inspectScreenPngStructure(bytes);
  const checked = checkedScreenPixelRegions(regions, width, height);
  return { width, height, regions: countScreenBlackPixels(await decode(blob, width, height), width, height, checked) };
}

/** Convert a deliberate drag on the displayed image to inclusive whole-pixel bounds. */
export function screenRegionFromDisplay(x1: number, y1: number, x2: number, y2: number,
  displayedWidth: number, displayedHeight: number, width: number, height: number): PixelCrop | null {
  if (![x1, y1, x2, y2, displayedWidth, displayedHeight].every(Number.isFinite) ||
      displayedWidth <= 0 || displayedHeight <= 0 || Math.abs(x2 - x1) < 2 || Math.abs(y2 - y1) < 2) return null;
  validateScreenImageDimensions(width, height);
  const clamp = (n: number) => Math.max(0, Math.min(1, n));
  const left = Math.floor(clamp(Math.min(x1, x2) / displayedWidth) * width);
  const top = Math.floor(clamp(Math.min(y1, y2) / displayedHeight) * height);
  const right = Math.ceil(clamp(Math.max(x1, x2) / displayedWidth) * width);
  const bottom = Math.ceil(clamp(Math.max(y1, y2) / displayedHeight) * height);
  return right > left && bottom > top ? { left, top, width: right - left, height: bottom - top } : null;
}
