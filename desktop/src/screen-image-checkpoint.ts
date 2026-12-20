import { validateScreenImageDimensions } from "./screen-image-limits";
import type { ScreenImageLineage } from "./screen-image-lineage";

export type ScreenImageCheckpoint = Readonly<{
  before: Blob; after: Blob; width: number; height: number; lineage: ScreenImageLineage | null;
}>;

/** Keep at most one explicitly requested previous image, bound to the resulting image. */
export function makeScreenImageCheckpoint(enabled: boolean, before: Blob, after: Blob, width: number, height: number,
  lineage: ScreenImageLineage | null): ScreenImageCheckpoint | null {
  if (!enabled) return null;
  try { validateScreenImageDimensions(width, height); } catch { return null; }
  if (!(before instanceof Blob) || !(after instanceof Blob) || before === after || !before.size || !after.size ||
      before.size > 12_000_000 || after.size > 12_000_000 || before.type !== "image/png" || after.type !== "image/png") return null;
  return { before, after, width, height, lineage: lineage ? { ...lineage } : null };
}

/** A checkpoint cannot restore over a different image, even one with identical bytes. */
export function matchesScreenImageCheckpoint(checkpoint: ScreenImageCheckpoint | null, current: Blob | null): checkpoint is ScreenImageCheckpoint {
  return !!checkpoint && !!current && checkpoint.after === current;
}
