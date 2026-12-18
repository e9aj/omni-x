export type ScreenCrop = { left: number; top: number; width: number; height: number };
export type PixelCrop = ScreenCrop;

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
