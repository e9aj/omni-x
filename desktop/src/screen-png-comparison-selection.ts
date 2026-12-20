import { SCREEN_PNG_READBACK_LIMIT } from "./screen-png-readback";

export type ScreenPngComparisonSelection = { kind: "file" | "prepared"; blob: Blob };

/** Selection is explicit. A prepared selection is valid only for that exact preview. */
export function selectScreenComparisonPng(blob: Blob | null | undefined, kind: "file" | "prepared"): ScreenPngComparisonSelection | null {
  if (!(blob instanceof Blob) || !blob.size || blob.size > SCREEN_PNG_READBACK_LIMIT) return null;
  return { kind, blob };
}

export function currentScreenComparisonPng(selection: ScreenPngComparisonSelection | null, reference: Blob | null): Blob | null {
  if (!selection || !(selection.blob instanceof Blob) || !selection.blob.size || selection.blob.size > SCREEN_PNG_READBACK_LIMIT ||
      (selection.kind !== "file" && (selection.kind !== "prepared" || selection.blob !== reference))) return null;
  return selection.blob;
}
