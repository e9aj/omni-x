export type ScreenResizePercent = 75 | 50;
export type ScreenResizeReviewIdentity = {
  sourceRevision: number;
  sourceUrl: string;
  sourceWidth: number;
  sourceHeight: number;
  percent: ScreenResizePercent;
  width: number;
  height: number;
};

/** Resize is an explicit local preview, never a change to the OS clipboard. */
export function screenResizeDimensions(width: number, height: number, percent: ScreenResizePercent): { width: number; height: number } {
  if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1 || width * height > 2_000_000 ||
      (percent !== 75 && percent !== 50)) throw new Error("The screenshot resize request is invalid.");
  return { width: Math.max(1, Math.round(width * percent / 100)), height: Math.max(1, Math.round(height * percent / 100)) };
}

export function screenResizeReviewMatches(
  review: ScreenResizeReviewIdentity,
  currentRevision: number,
  currentUrl: string,
  currentWidth: number,
  currentHeight: number,
): boolean {
  if (review.sourceRevision !== currentRevision || !review.sourceUrl || review.sourceUrl !== currentUrl ||
      review.sourceWidth !== currentWidth || review.sourceHeight !== currentHeight) return false;
  try {
    const size = screenResizeDimensions(currentWidth, currentHeight, review.percent);
    return size.width === review.width && size.height === review.height;
  } catch { return false; }
}
