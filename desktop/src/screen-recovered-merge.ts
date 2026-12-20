export type ScreenMergeBlock = { before: string; after: string };
export type ScreenRecoveredMerge = { baseline: string; current: string; blocks: ScreenMergeBlock[];
  parts: Array<{ same: string } | ScreenMergeBlock> };

/** Compare exact text snapshots, preserving their original line endings. */
export function compareRecoveredScreenText(baseline: string, current: string): ScreenRecoveredMerge {
  if (typeof baseline !== "string" || typeof current !== "string" || !baseline.trim() || !current.trim() ||
      baseline.length > 20_000 || current.length > 20_000 || baseline.includes("\0") || current.includes("\0")) {
    throw new Error("Use 1–20,000 characters of reviewed text.");
  }
  const lines = (text: string) => text.match(/[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$/g) ?? [];
  const a = lines(baseline), b = lines(current);
  if (a.length > 200 || b.length > 200) throw new Error("Use at most 200 lines per review.");
  const width = b.length + 1, lengths = new Uint16Array((a.length + 1) * width);
  for (let i = a.length - 1; i >= 0; --i) for (let j = b.length - 1; j >= 0; --j) {
    lengths[i * width + j] = a[i] === b[j] ? 1 + lengths[(i + 1) * width + j + 1]
      : Math.max(lengths[(i + 1) * width + j], lengths[i * width + j + 1]);
  }
  const blocks: ScreenMergeBlock[] = [], parts: ScreenRecoveredMerge["parts"] = [];
  let i = 0, j = 0, block: ScreenMergeBlock | undefined;
  function flush() { if (block) { blocks.push(block); parts.push(block); block = undefined; } }
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      flush(); parts.push({ same: a[i++] }); ++j;
    } else {
      block ??= { before: "", after: "" };
      if (i < a.length && (j === b.length || lengths[(i + 1) * width + j] >= lengths[i * width + j + 1])) block.before += a[i++];
      else block.after += b[j++];
    }
  }
  flush();
  return { baseline, current, blocks, parts };
}

/** Rebuild from the exact snapshots before applying a reviewed selection. */
export function mergeRecoveredScreenText(review: ScreenRecoveredMerge, baseline: string, current: string, selected: number[]): string {
  if (review.baseline !== baseline || review.current !== current || !Array.isArray(selected) || !selected.length ||
      new Set(selected).size !== selected.length) throw new Error("The text or selection changed. Compare again.");
  const checked = compareRecoveredScreenText(baseline, current);
  if (JSON.stringify(checked.blocks) !== JSON.stringify(review.blocks) ||
      selected.some(i => !Number.isSafeInteger(i) || i < 0 || i >= checked.blocks.length)) throw new Error("Invalid selection.");
  const chosen = new Set(selected);
  let index = 0;
  const result = checked.parts.map(part => "same" in part ? part.same : chosen.has(index++) ? part.after : part.before).join("");
  if (result.length > 20_000 || (result.match(/\r\n|\r|\n/g)?.length ?? 0) >= 200) throw new Error("The merged text exceeds the review limit.");
  return result;
}
