export type ScreenImageSource = "clipboard" | "file";
export type ScreenImageLineage = {
  source: ScreenImageSource;
  crops: number;
  redactions: number;
  redactedRegions: number;
  resizes: number;
};
export type ScreenImageOperation = { kind: "crop" } | { kind: "resize" } | { kind: "redact"; regions: number };

/** Session-only operation counts. No image, text, path or coordinates are retained. */
export function newScreenImageLineage(source: ScreenImageSource): ScreenImageLineage {
  if (source !== "clipboard" && source !== "file") throw new Error("Unknown screenshot source.");
  return { source, crops: 0, redactions: 0, redactedRegions: 0, resizes: 0 };
}

export function recordScreenImageOperation(lineage: ScreenImageLineage | null, operation: ScreenImageOperation): ScreenImageLineage | null {
  if (!lineage) return null;
  if (operation.kind === "crop") return { ...lineage, crops: lineage.crops + 1 };
  if (operation.kind === "resize") return { ...lineage, resizes: lineage.resizes + 1 };
  if (operation.kind !== "redact" || !Number.isSafeInteger(operation.regions) || operation.regions < 1 || operation.regions > 8) {
    throw new Error("Invalid screenshot operation.");
  }
  return { ...lineage, redactions: lineage.redactions + 1, redactedRegions: lineage.redactedRegions + operation.regions };
}

/** Restoring the original discards all transformations of the current image. */
export function restoreScreenImageLineage(lineage: ScreenImageLineage | null): ScreenImageLineage | null {
  return lineage ? newScreenImageLineage(lineage.source) : null;
}
