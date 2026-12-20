import { readStudioMatrixImport, reviewedStudioMatrixImport, type ReviewedMatrixImport } from "./studio-matrix-import";
import { scoreStudioMatrix, validateStudioMatrix, type StudioMatrix, type StudioMatrixScore } from "./studio-matrix";

export type MatrixChangeReview = { source: ReviewedMatrixImport; target: StudioMatrix; report: string };

function escapeText(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1");
}

function rank(scores: StudioMatrixScore[], option: string): string {
  const score = scores.find(item => item.option === option);
  if (!score) return "Absent";
  const position = 1 + scores.filter(item => item.weighted > score.weighted).length;
  const tied = scores.filter(item => item.weighted === score.weighted).length > 1;
  return `${score.weighted}/${score.maximum} · ${tied ? "joint " : ""}rank ${position}`;
}

/** Compare complete, exact-name snapshots without changing either matrix. */
export function reviewMatrixChanges(source: ReviewedMatrixImport, target: StudioMatrix): MatrixChangeReview {
  const before = reviewedStudioMatrixImport(source), after = validateStudioMatrix(target);
  const hidden = /[\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u;
  const allText = (matrix: StudioMatrix) => [matrix.title, ...matrix.options,
    ...matrix.criteria.flatMap(item => [item.label, item.note])];
  if ([...allText(before), ...allText(after)].some(text => hidden.test(text))) throw new Error("Hidden formatting characters cannot be compared safely.");
  if (before.title !== after.title) throw new Error("The matrix titles must match exactly.");
  const beforeScores = scoreStudioMatrix(before), afterScores = scoreStudioMatrix(after);
  const lines = [`# Decision matrix changes — ${escapeText(after.title)}`, "",
    "Local comparison of a selected Studio snapshot and current editor values. Exact names identify matching options and criteria. Renames appear as removals and additions. Scores are user-entered and unverified. Ranks use weighted totals, with equal totals sharing a rank. No recommendation is inferred.", "",
    "## Weighted totals and ranks", ""];
  const options = [...before.options, ...after.options.filter(option => !before.options.includes(option))];
  for (const option of options) lines.push(`- ${escapeText(option)}: ${rank(beforeScores, option)} → ${rank(afterScores, option)}`);
  const changes: string[] = [];
  for (const option of before.options.filter(option => !after.options.includes(option))) changes.push(`Option removed: ${escapeText(option)}`);
  for (const option of after.options.filter(option => !before.options.includes(option))) changes.push(`Option added: ${escapeText(option)}`);
  const sameOrder = (a: string[], b: string[]) => JSON.stringify(a.filter(item => b.includes(item))) === JSON.stringify(b.filter(item => a.includes(item)));
  if (!sameOrder(before.options, after.options)) changes.push("Existing options reordered.");
  if (!sameOrder(before.criteria.map(item => item.label), after.criteria.map(item => item.label))) changes.push("Existing criteria reordered.");
  for (const old of before.criteria.filter(item => !after.criteria.some(next => next.label === item.label))) changes.push(`Criterion removed: ${escapeText(old.label)}`);
  for (const next of after.criteria) {
    const old = before.criteria.find(item => item.label === next.label);
    if (!old) { changes.push(`Criterion added: ${escapeText(next.label)}`); continue; }
    const name = escapeText(next.label);
    if (old.weight !== next.weight) changes.push(`${name} weight: ${old.weight} → ${next.weight}`);
    if (old.note !== next.note) changes.push(`${name} note: ${escapeText(old.note || "(empty)")} → ${escapeText(next.note || "(empty)")}`);
    for (const option of after.options.filter(item => before.options.includes(item))) {
      const previous = old.scores[before.options.indexOf(option)], current = next.scores[after.options.indexOf(option)];
      if (previous !== current) changes.push(`${name} · ${escapeText(option)} score: ${previous}/5 → ${current}/5`);
    }
  }
  lines.push("", "## Input changes", "", ...(changes.length ? changes.map(change => `- ${change}`) : ["No differences in matched inputs."]), "");
  for (const [heading, matrix] of [["Previous", before], ["Current", after]] as const) {
    lines.push(`## ${heading} inputs`, "", `Options in order: ${matrix.options.map(escapeText).join(" · ")}`, "");
    for (const criterion of matrix.criteria) {
      lines.push(`- ${escapeText(criterion.label)} · Weight ${criterion.weight} · ${matrix.options.map((option, index) => `${escapeText(option)} ${criterion.scores[index]}/5`).join(" · ")}${criterion.note ? ` · Note: ${escapeText(criterion.note)}` : ""}`);
    }
    lines.push("");
  }
  return { source: { ...source, matrix: before }, target: { ...target, options: [...target.options], criteria: target.criteria.map(item => ({ ...item, scores: [...item.scores] })) }, report: lines.join("\n") };
}

/** Re-read the selected file and verify the editor again before staging the report. */
export async function reviewedMatrixChanges(review: MatrixChangeReview, file: Pick<File, "name" | "size" | "arrayBuffer">,
  target: () => StudioMatrix, current: () => boolean): Promise<string> {
  if (!current()) throw new Error("The comparison is no longer active.");
  const source = await readStudioMatrixImport(file);
  if (!current()) throw new Error("The comparison is no longer active.");
  const fresh = reviewMatrixChanges(source, target());
  if (JSON.stringify(fresh) !== JSON.stringify(review)) throw new Error("The source or current matrix changed. Compare again.");
  return fresh.report;
}
