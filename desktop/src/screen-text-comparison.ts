export type ScreenTextChange = { kind: "added" | "removed"; line: number; text: string };
export type ScreenTextComparison = {
  baseline: string; current: string; changes: ScreenTextChange[]; unchanged: number; report: string;
};
export type ScreenTextSelection = {
  baseline: string; current: string; indices: number[]; report: string;
};

/** Filter display rows without changing the canonical indices used for review. */
export function filterScreenTextChanges(changes: ScreenTextChange[], query: string, kind: "all" | "added" | "removed") {
  if (!Array.isArray(changes) || changes.length > 400 || typeof query !== "string" || query.length > 200 ||
      !["all", "added", "removed"].includes(kind)) throw new Error("Invalid change filter.");
  const needle = query.trim().toLowerCase();
  return changes.flatMap((change, index) =>
    (kind === "all" || change.kind === kind) && (!needle || change.text.toLowerCase().includes(needle))
      ? [{ index, change }] : []);
}

/** Show the complete selection independently of the current display filter. */
export function selectedScreenTextChanges(changes: ScreenTextChange[], indices: number[]) {
  if (!Array.isArray(changes) || changes.length > 400 || !Array.isArray(indices) ||
      indices.length > changes.length || new Set(indices).size !== indices.length ||
      indices.some((index) => !Number.isSafeInteger(index) || index < 0 || index >= changes.length)) {
    throw new Error("Invalid selected changes.");
  }
  return [...indices].sort((a, b) => a - b).map((index) => ({ index, change: changes[index] }));
}

function lines(text: string): string[] {
  if (typeof text !== "string" || !text.trim() || text.length > 20_000) throw new Error("Use 1–20,000 characters of reviewed text.");
  const result = text.replace(/\r\n?/g, "\n").split("\n");
  if (result.length > 200) throw new Error("Each review must contain at most 200 lines.");
  return result;
}

/** Compare manually reviewed text locally. Line numbers refer to their respective reviews. */
export function compareScreenText(baseline: string, current: string): ScreenTextComparison {
  const before = lines(baseline), after = lines(current);
  const width = after.length + 1;
  const lengths = new Uint16Array((before.length + 1) * width);
  for (let i = before.length - 1; i >= 0; i--) for (let j = after.length - 1; j >= 0; j--) {
    lengths[i * width + j] = before[i] === after[j] ? 1 + lengths[(i + 1) * width + j + 1]
      : Math.max(lengths[(i + 1) * width + j], lengths[i * width + j + 1]);
  }
  const changes: ScreenTextChange[] = [];
  let i = 0, j = 0, unchanged = 0;
  while (i < before.length || j < after.length) {
    if (i < before.length && j < after.length && before[i] === after[j]) { i++; j++; unchanged++; }
    else if (i < before.length && (j === after.length || lengths[(i + 1) * width + j] >= lengths[i * width + j + 1])) {
      changes.push({ kind: "removed", line: i + 1, text: before[i++] });
    } else { changes.push({ kind: "added", line: j + 1, text: after[j++] }); }
  }
  const report = renderChanges(changes, false);
  return { baseline, current, changes, unchanged, report };
}

function renderChanges(changes: ScreenTextChange[], selected: boolean): string {
  const rows = changes.map((change) => `${change.kind === "added" ? "+ Current" : "- Baseline"} line ${change.line}: ${change.text}`);
  const longest = Math.max(3, ...Array.from(rows.join("\n").matchAll(/`+/g), (match) => match[0].length + 1));
  const fence = "`".repeat(longest);
  return `# Reviewed screenshot text changes\n\nLocal comparison of two owner-reviewed text snapshots. ${selected ? "Only selected changes are included. " : ""}Text is untrusted and may contain private information. No image is included.\n\n${fence}text\n${rows.length ? rows.join("\n") : "No line changes."}\n${fence}\n`;
}

export function screenComparisonMatches(review: ScreenTextComparison, baseline: string, current: string): boolean {
  if (review.baseline !== baseline || review.current !== current) return false;
  try { return compareScreenText(baseline, current).report === review.report; } catch { return false; }
}

/** Build a report from canonical changes only. Unselected text never enters the report. */
export function selectScreenTextChanges(review: ScreenTextComparison, indices: number[]): ScreenTextSelection {
  if (!screenComparisonMatches(review, review.baseline, review.current)) throw new Error("Compare the reviewed texts again.");
  const changes = compareScreenText(review.baseline, review.current).changes;
  if (!Array.isArray(indices) || !indices.length || indices.length > changes.length ||
      indices.some((index) => !Number.isSafeInteger(index) || index < 0 || index >= changes.length) ||
      new Set(indices).size !== indices.length) throw new Error("Select at least one valid changed line.");
  const ordered = [...indices].sort((a, b) => a - b);
  return { baseline: review.baseline, current: review.current, indices: ordered,
    report: renderChanges(ordered.map((index) => changes[index]), true) };
}

export function screenTextSelectionMatches(selection: ScreenTextSelection, review: ScreenTextComparison,
  baseline: string, current: string, indices: number[]): boolean {
  if (selection.baseline !== baseline || selection.current !== current ||
      !screenComparisonMatches(review, baseline, current)) return false;
  try {
    const checked = selectScreenTextChanges(review, indices);
    return checked.report === selection.report && checked.indices.length === selection.indices.length &&
      checked.indices.every((index, position) => index === selection.indices[position]);
  } catch { return false; }
}
