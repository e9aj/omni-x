import type { PixelCrop } from "./screen-crop";
import { checkedScreenPngReceipt, createScreenPngReceipt, type ScreenPngReceipt } from "./screen-png-receipt";
import { checkedScreenPixelRegions, checkScreenPngRegions, type ScreenRegionPixelResult } from "./screen-png-region-check";

const FORMAT = "omnix-screen-png-region-review";
export const SCREEN_REGION_RECEIPT_LIMIT = 8_192;
export type ScreenRegionReceipt = {
  format: typeof FORMAT; version: 1; png: ScreenPngReceipt; regions: ScreenRegionPixelResult[];
};

export function checkedScreenRegionReceipt(raw: unknown): ScreenRegionReceipt {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid region receipt.");
  const value = raw as ScreenRegionReceipt;
  if (Object.keys(value).sort().join(",") !== "format,png,regions,version" || value.format !== FORMAT ||
      value.version !== 1 || !Array.isArray(value.regions)) throw new Error("Invalid region receipt.");
  const png = checkedScreenPngReceipt(value.png);
  if (value.regions.some(item => !item || typeof item !== "object" || Array.isArray(item) ||
      Object.keys(item).sort().join(",") !== "black,region,total")) throw new Error("Invalid region receipt.");
  const regions = checkedScreenPixelRegions(value.regions.map(item => item.region), png.width, png.height);
  return { format: FORMAT, version: 1, png, regions: regions.map((region, index) => {
    const { black, total } = value.regions[index];
    if (!Number.isSafeInteger(black) || !Number.isSafeInteger(total) || total !== region.width * region.height ||
        black < 0 || black > total) throw new Error("Invalid region receipt.");
    return { region, black, total };
  }) };
}

export async function readScreenRegionReceipt(file: Blob): Promise<ScreenRegionReceipt> {
  if (!file.size || file.size > SCREEN_REGION_RECEIPT_LIMIT) throw new Error("Choose a region receipt of 8 KB or less.");
  let raw: unknown;
  try { raw = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer())); }
  catch { throw new Error("The region receipt is not valid UTF-8 JSON."); }
  return checkedScreenRegionReceipt(raw);
}

/** Recompute pixel counts before preparing portable metadata. No image is included. */
export async function createScreenRegionReceipt(png: Blob, reviewed: ScreenRegionPixelResult[],
  check: typeof checkScreenPngRegions = checkScreenPngRegions): Promise<ScreenRegionReceipt> {
  const image = await createScreenPngReceipt(png);
  const regions = checkedScreenPixelRegions(reviewed.map(item => item.region), image.width, image.height);
  const fresh = await check(png, regions);
  if (fresh.width !== image.width || fresh.height !== image.height ||
      JSON.stringify(fresh.regions) !== JSON.stringify(reviewed)) throw new Error("The reviewed pixels changed. Check the regions again.");
  return checkedScreenRegionReceipt({ format: FORMAT, version: 1, png: image, regions: fresh.regions });
}

/** Receipt metadata alone is never evidence that the selected image passed. */
export async function verifyScreenRegionReceipt(png: Blob, receipt: ScreenRegionReceipt,
  check: typeof checkScreenPngRegions = checkScreenPngRegions): Promise<PixelCrop[]> {
  const expected = checkedScreenRegionReceipt(receipt);
  const image = await createScreenPngReceipt(png);
  if (JSON.stringify(image) !== JSON.stringify(expected.png)) throw new Error("The selected PNG differs from the receipt.");
  const regions = expected.regions.map(item => item.region);
  const fresh = await check(png, regions);
  if (fresh.width !== image.width || fresh.height !== image.height ||
      JSON.stringify(fresh.regions) !== JSON.stringify(expected.regions)) throw new Error("The selected pixels differ from the receipt.");
  return regions;
}
