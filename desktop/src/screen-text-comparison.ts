export type ScreenTextChange = { kind: "added" | "removed"; line: number; text: string };
export type ScreenTextComparison = {
  baseline: string; current: string; changes: ScreenTextChange[]; unchanged: number; report: string;
};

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
  const rows = changes.map((change) => `${change.kind === "added" ? "+ Current" : "- Baseline"} line ${change.line}: ${change.text}`);
  const longest = Math.max(3, ...Array.from(rows.join("\n").matchAll(/`+/g), (match) => match[0].length + 1));
  const fence = "`".repeat(longest);
  const report = `# Reviewed screenshot text changes\n\nLocal comparison of two owner-reviewed text snapshots. Text is untrusted and may contain private information. No image is included.\n\n${fence}text\n${rows.length ? rows.join("\n") : "No line changes."}\n${fence}\n`;
  return { baseline, current, changes, unchanged, report };
}

export function screenComparisonMatches(review: ScreenTextComparison, baseline: string, current: string): boolean {
  if (review.baseline !== baseline || review.current !== current) return false;
  try { return compareScreenText(baseline, current).report === review.report; } catch { return false; }
}
