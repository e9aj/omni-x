import type { PixelCrop } from "./screen-crop";

export type ScreenRegionEdit = {
  imageUrl: string; width: number; height: number; index: number; queue: PixelCrop[]; next: PixelCrop;
};

function validRegion(region: PixelCrop, width: number, height: number): boolean {
  return !!region && Object.keys(region).sort().join(",") === "height,left,top,width" &&
    Object.values(region).every(Number.isSafeInteger) && region.left >= 0 && region.top >= 0 &&
    region.width > 0 && region.height > 0 && region.left + region.width <= width && region.top + region.height <= height;
}
const sameRegion = (a: PixelCrop, b: PixelCrop) =>
  a.left === b.left && a.top === b.top && a.width === b.width && a.height === b.height;

/** Review a queue change without touching the image or its pixels. */
export function previewScreenRegionEdit(queue: PixelCrop[], index: number, next: PixelCrop,
  imageUrl: string, width: number, height: number): ScreenRegionEdit {
  if (!imageUrl || !Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1 ||
      width * height > 2_000_000 || !Array.isArray(queue) || !queue.length || queue.length > 8 ||
      !Number.isSafeInteger(index) || index < 0 || index >= queue.length ||
      queue.some((region) => !validRegion(region, width, height)) || !validRegion(next, width, height) ||
      queue.some((region, position) => position !== index && sameRegion(region, next))) {
    throw new Error("Enter a distinct whole-pixel region within the screenshot.");
  }
  return { imageUrl, width, height, index, queue: queue.map((region) => ({ ...region })), next: { ...next } };
}

export function screenRegionEditMatches(review: ScreenRegionEdit, queue: PixelCrop[], imageUrl: string,
  width: number, height: number, next: PixelCrop): boolean {
  if (review.imageUrl !== imageUrl || review.width !== width || review.height !== height) return false;
  try {
    const current = previewScreenRegionEdit(queue, review.index, next, imageUrl, width, height);
    return JSON.stringify(current) === JSON.stringify(review);
  } catch { return false; }
}
