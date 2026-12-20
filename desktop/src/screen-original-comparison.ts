import type { ReviewedImage } from "./screen-image-history";
import { validateScreenImageDimensions } from "./screen-image-limits";
import { decodeScreenPngPixels } from "./screen-png-region-check";
import { compareScreenPixels } from "./screen-png-compare";

export type ScreenImageSnapshot = Readonly<ReviewedImage>;

/** Compare already-retained local images at matching coordinates, without creating URLs or files. */
export async function compareRetainedScreenImages(original: ScreenImageSnapshot, current: ScreenImageSnapshot,
  isCurrent: () => boolean, decode: (blob: Blob, width: number, height: number) => Promise<Uint8ClampedArray> = decodeScreenPngPixels) {
  const requireCurrent = () => { if (!isCurrent()) throw new Error("The image revision changed."); };
  requireCurrent();
  for (const image of [original, current]) {
    validateScreenImageDimensions(image.width, image.height);
    if (!image.blob.size || image.blob.size > 12_000_000) throw new Error("The retained image exceeds the local comparison limit.");
  }
  if (original.width !== current.width || original.height !== current.height) {
    throw new Error("Image dimensions differ. Review the images side by side.");
  }
  const before = await decode(original.blob, original.width, original.height);
  requireCurrent();
  const after = await decode(current.blob, current.width, current.height);
  requireCurrent();
  return compareScreenPixels(before, after, original.width, original.height);
}
