import { validateScreenImageDimensions } from "./screen-image-limits";
import { inspectScreenPngStructure, SCREEN_PNG_READBACK_LIMIT, verifyScreenPngReadback } from "./screen-png-readback";

const FORMAT = "omnix-screen-png-receipt";
export const SCREEN_PNG_RECEIPT_LIMIT = 2_048;
export type ScreenPngReceipt = {
  format: typeof FORMAT; version: 1; sha256: string; bytes: number; width: number; height: number;
};

export function checkedScreenPngReceipt(value: unknown): ScreenPngReceipt {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Invalid PNG receipt.");
  const item = value as ScreenPngReceipt;
  if (Object.keys(item).sort().join(",") !== "bytes,format,height,sha256,version,width" ||
      item.format !== FORMAT || item.version !== 1 || typeof item.sha256 !== "string" ||
      !/^[a-f0-9]{64}$/.test(item.sha256) || !Number.isSafeInteger(item.bytes) ||
      item.bytes < 45 || item.bytes > SCREEN_PNG_READBACK_LIMIT) throw new Error("Invalid PNG receipt.");
  validateScreenImageDimensions(item.width, item.height);
  return { format: FORMAT, version: 1, sha256: item.sha256, bytes: item.bytes, width: item.width, height: item.height };
}

async function digest(bytes: Uint8Array<ArrayBuffer>): Promise<string> {
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** A receipt fingerprints the exact prepared PNG. It does not authenticate its origin. */
export async function createScreenPngReceipt(png: Blob): Promise<ScreenPngReceipt> {
  if (!png.size || png.size > SCREEN_PNG_READBACK_LIMIT) throw new Error("Choose a PNG of 12 MB or less.");
  const bytes = new Uint8Array(await png.arrayBuffer());
  const { width, height } = inspectScreenPngStructure(bytes);
  return checkedScreenPngReceipt({ format: FORMAT, version: 1, sha256: await digest(bytes), bytes: bytes.length, width, height });
}

export async function readScreenPngReceipt(file: Blob): Promise<ScreenPngReceipt> {
  if (!file.size || file.size > SCREEN_PNG_RECEIPT_LIMIT) throw new Error("Choose a PNG receipt of 2 KB or less.");
  let value: unknown;
  try { value = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer())); }
  catch { throw new Error("The PNG receipt is not valid UTF-8 JSON."); }
  return checkedScreenPngReceipt(value);
}

/** Verify the selected PNG locally, including the existing structure and opacity checks. */
export async function verifyScreenPngReceipt(png: Blob, receipt: ScreenPngReceipt,
  verify: typeof verifyScreenPngReadback = verifyScreenPngReadback): Promise<boolean> {
  const expected = checkedScreenPngReceipt(receipt);
  if (png.size !== expected.bytes) return false;
  const checked = await verify(png, null);
  if (checked.width !== expected.width || checked.height !== expected.height || checked.bytes !== expected.bytes) return false;
  return (await createScreenPngReceipt(png)).sha256 === expected.sha256;
}
