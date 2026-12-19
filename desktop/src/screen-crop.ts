export type ScreenCrop = { left: number; top: number; width: number; height: number };
export type PixelCrop = ScreenCrop;
export type ScreenCropReviewIdentity = { sourceRevision: number; sourceUrl: string; bounds: PixelCrop };

export function screenCropPixels(imageWidth: number, imageHeight: number, crop: ScreenCrop): PixelCrop {
  if (!Number.isSafeInteger(imageWidth) || !Number.isSafeInteger(imageHeight) || imageWidth < 1 || imageHeight < 1 || imageWidth * imageHeight > 2_000_000 ||
      Object.values(crop).some((value) => !Number.isSafeInteger(value)) ||
      crop.left < 0 || crop.top < 0 || crop.width < 1 || crop.height < 1 ||
      crop.left + crop.width > 100 || crop.top + crop.height > 100) {
    throw new Error("Enter whole-number crop percentages within the image.");
  }
  const left = Math.floor(imageWidth * crop.left / 100);
  const top = Math.floor(imageHeight * crop.top / 100);
  const right = Math.min(imageWidth, Math.ceil(imageWidth * (crop.left + crop.width) / 100));
  const bottom = Math.min(imageHeight, Math.ceil(imageHeight * (crop.top + crop.height) / 100));
  if (right <= left || bottom <= top) throw new Error("The selected crop contains no pixels.");
  return { left, top, width: right - left, height: bottom - top };
}

export function screenCropReviewMatches(
  review: ScreenCropReviewIdentity,
  currentRevision: number,
  currentUrl: string,
  imageWidth: number,
  imageHeight: number,
  crop: ScreenCrop,
): boolean {
  if (review.sourceRevision !== currentRevision || !review.sourceUrl || review.sourceUrl !== currentUrl) return false;
  try {
    const bounds = screenCropPixels(imageWidth, imageHeight, crop);
    return bounds.left === review.bounds.left && bounds.top === review.bounds.top && bounds.width === review.bounds.width && bounds.height === review.bounds.height;
  } catch { return false; }
}

/** Snap a deliberate pointer rectangle outward to the existing whole-percent controls. */
export function screenCropFromDrag(
  startX: number, startY: number, endX: number, endY: number,
  displayedWidth: number, displayedHeight: number,
): ScreenCrop | null {
  if ([startX, startY, endX, endY, displayedWidth, displayedHeight].some((value) => !Number.isFinite(value)) || displayedWidth <= 0 || displayedHeight <= 0) return null;
  if (Math.abs(endX - startX) < 4 || Math.abs(endY - startY) < 4) return null;
  const clamp = (value: number) => Math.max(0, Math.min(1, value));
  const left = Math.floor(clamp(Math.min(startX, endX) / displayedWidth) * 100);
  const top = Math.floor(clamp(Math.min(startY, endY) / displayedHeight) * 100);
  const right = Math.ceil(clamp(Math.max(startX, endX) / displayedWidth) * 100);
  const bottom = Math.ceil(clamp(Math.max(startY, endY) / displayedHeight) * 100);
  if (right <= left || bottom <= top) return null;
  return { left, top, width: right - left, height: bottom - top };
}

/** Match the outline to the exact integer pixels used by the crop preview. */
export function screenCropOverlay(imageWidth: number, imageHeight: number, crop: ScreenCrop): ScreenCrop {
  const pixels = screenCropPixels(imageWidth, imageHeight, crop);
  return {
    left: pixels.left / imageWidth * 100,
    top: pixels.top / imageHeight * 100,
    width: pixels.width / imageWidth * 100,
    height: pixels.height / imageHeight * 100,
  };
}

export function screenRedactionQueueMatches(
  review: { sourceRevision: number; sourceUrl: string; regions: PixelCrop[] },
  revision: number, url: string, regions: PixelCrop[],
): boolean {
  return review.sourceRevision === revision && !!url && review.sourceUrl === url &&
    regions.length > 0 && JSON.stringify(review.regions) === JSON.stringify(regions);
}
