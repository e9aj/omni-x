export type TrialResultLine = {
  kind: "same" | "source" | "proposed";
  text: string;
  sourceLine: number | null;
  proposedLine: number | null;
};

/** Compare exact saved lines for review. Oversized inputs remain available in full elsewhere. */
export function compareTrialResultLines(source: string, proposed: string): TrialResultLine[] | null {
  if (typeof source !== "string" || typeof proposed !== "string" || source.length > 4000 || proposed.length > 4000) return null;
  const a = source.split("\n"), b = proposed.split("\n");
  if (a.length > 120 || b.length > 120) return null;
  const width = b.length + 1;
  const lengths = new Uint16Array((a.length + 1) * width);
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lengths[i * width + j] = a[i] === b[j]
        ? 1 + lengths[(i + 1) * width + j + 1]
        : Math.max(lengths[(i + 1) * width + j], lengths[i * width + j + 1]);
    }
  }
  const lines: TrialResultLine[] = [];
  let i = 0, j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      lines.push({ kind: "same", text: a[i], sourceLine: i + 1, proposedLine: j + 1 }); i++; j++;
    } else if (i < a.length && (j === b.length || lengths[(i + 1) * width + j] >= lengths[i * width + j + 1])) {
      lines.push({ kind: "source", text: a[i], sourceLine: i + 1, proposedLine: null }); i++;
    } else {
      lines.push({ kind: "proposed", text: b[j], sourceLine: null, proposedLine: j + 1 }); j++;
    }
  }
  return lines;
}
