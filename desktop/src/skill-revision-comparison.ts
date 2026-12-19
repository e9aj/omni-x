export type SkillRevisionSnapshot = { name: string; sha256: string; description: string; instructions: string };
export type SkillRevisionLine = { kind: "same" | "removed" | "added"; text: string; oldLine?: number; newLine?: number };

/** Compare bounded instruction text locally. Large line counts use a full-text view. */
export function compareSkillRevision(before: string, after: string): SkillRevisionLine[] | null {
  if (typeof before !== "string" || typeof after !== "string" || before.length > 15_000 || after.length > 15_000) {
    throw new Error("Skill instructions exceed the comparison limit.");
  }
  const split = (text: string) => text ? text.replace(/\r\n?/g, "\n").split("\n") : [];
  const a = split(before), b = split(after);
  if (a.length > 250 || b.length > 250) return null;
  const width = b.length + 1;
  const lengths = new Uint16Array((a.length + 1) * width);
  for (let i = a.length - 1; i >= 0; --i) {
    for (let j = b.length - 1; j >= 0; --j) {
      lengths[i * width + j] = a[i] === b[j]
        ? 1 + lengths[(i + 1) * width + j + 1]
        : Math.max(lengths[(i + 1) * width + j], lengths[i * width + j + 1]);
    }
  }
  const result: SkillRevisionLine[] = [];
  let i = 0, j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      result.push({ kind: "same", text: a[i], oldLine: i + 1, newLine: j + 1 }); ++i; ++j;
    } else if (i < a.length && (j === b.length || lengths[(i + 1) * width + j] >= lengths[i * width + j + 1])) {
      result.push({ kind: "removed", text: a[i], oldLine: i + 1 }); ++i;
    } else {
      result.push({ kind: "added", text: b[j], newLine: j + 1 }); ++j;
    }
  }
  return result;
}
