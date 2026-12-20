import type { PixelCrop } from "./screen-crop";
import { checkedScreenPixelRegions, decodeScreenPngPixels } from "./screen-png-region-check";
import { inspectScreenPngStructure, requireOpaqueScreenPixels, SCREEN_PNG_READBACK_LIMIT } from "./screen-png-readback";
import { validateScreenImageDimensions } from "./screen-image-limits";

export type ScreenPixelComparison = {
  width: number; height: number; changed: number; total: number; bounds: PixelCrop | null;
  region: PixelCrop | null; inside: number | null; outside: number | null; map?: Uint8Array;
};

/** Compare opaque decoded pixels without retaining or exporting either image. */
export function compareScreenPixels(before: Uint8ClampedArray, after: Uint8ClampedArray,
  width: number, height: number, region: PixelCrop | null = null, includeMap = false): ScreenPixelComparison {
  validateScreenImageDimensions(width, height);
  if (!(before instanceof Uint8ClampedArray) || !(after instanceof Uint8ClampedArray) ||
      before.length !== width * height * 4 || after.length !== before.length) throw new Error("Decoded pixels are invalid.");
  requireOpaqueScreenPixels(before); requireOpaqueScreenPixels(after);
  if (includeMap && (width > 8192 || height > 8192)) throw new Error("The pixel map is limited to 8,192 pixels per side.");
  const map = includeMap ? new Uint8Array(width * height) : undefined;
  const checked = region ? checkedScreenPixelRegions([region], width, height)[0] : null;
  let changed = 0, inside = 0, left = width, top = height, right = -1, bottom = -1;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      if (before[i] === after[i] && before[i + 1] === after[i + 1] && before[i + 2] === after[i + 2]) continue;
      if (map) map[y * width + x] = 1;
      changed++; left = Math.min(left, x); top = Math.min(top, y); right = Math.max(right, x); bottom = Math.max(bottom, y);
      if (checked && x >= checked.left && x < checked.left + checked.width && y >= checked.top && y < checked.top + checked.height) inside++;
    }
  }
  return { width, height, changed, total: width * height,
    bounds: changed ? { left, top, width: right - left + 1, height: bottom - top + 1 } : null,
    region: checked, inside: checked ? inside : null, outside: checked ? changed - inside : null,
    ...(map ? { map } : {}) };
}

/** Validate both selected PNGs before decoding; no filesystem or network access. */
export async function compareScreenPngs(before: Blob, after: Blob, region: PixelCrop | null = null,
  decode: (blob: Blob, width: number, height: number) => Promise<Uint8ClampedArray> = decodeScreenPngPixels,
  includeMap = false) {
  if (!before.size || !after.size || before.size > SCREEN_PNG_READBACK_LIMIT || after.size > SCREEN_PNG_READBACK_LIMIT) {
    throw new Error("Choose two reviewed PNGs of 12 MB or less each.");
  }
  const a = inspectScreenPngStructure(new Uint8Array(await before.arrayBuffer()));
  const b = inspectScreenPngStructure(new Uint8Array(await after.arrayBuffer()));
  if (a.width !== b.width || a.height !== b.height) throw new Error("PNG dimensions differ. Pixel alignment cannot be compared.");
  if (includeMap && (a.width > 8192 || a.height > 8192)) throw new Error("The pixel map is limited to 8,192 pixels per side.");
  if (region) checkedScreenPixelRegions([region], a.width, a.height);
  const first = await decode(before, a.width, a.height);
  const second = await decode(after, b.width, b.height);
  return compareScreenPixels(first, second, a.width, a.height, region, includeMap);
}

/** Render only a binary change mask as opaque monochrome pixels. */
export function screenChangeMapRgba(map: Uint8Array, width: number, height: number): Uint8ClampedArray {
  validateScreenImageDimensions(width, height);
  if (width > 8192 || height > 8192 || !(map instanceof Uint8Array) || map.length !== width * height) {
    throw new Error("The pixel map is invalid.");
  }
  const rgba = new Uint8ClampedArray(map.length * 4);
  for (let index = 0; index < map.length; index++) {
    if (map[index] !== 0 && map[index] !== 1) throw new Error("The pixel map is invalid.");
    const shade = map[index] ? 255 : 0;
    rgba[index * 4] = shade; rgba[index * 4 + 1] = shade; rgba[index * 4 + 2] = shade; rgba[index * 4 + 3] = 255;
  }
  return rgba;
}
