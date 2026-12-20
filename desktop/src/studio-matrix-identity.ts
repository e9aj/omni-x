import type { StudioMatrix } from "./studio-matrix";

// Match the matrix renderer's whitespace normalisation when deciding identity.
const identity = (value: string) => value.replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim();

/** Renaming a scored option must not silently transfer its evidence to another option. */
export function renameStudioMatrixOption(matrix: StudioMatrix, index: number, label: string) {
  if (!Number.isInteger(index) || index < 0 || index >= matrix.options.length) throw new Error("Choose an existing option.");
  const changed = identity(matrix.options[index]) !== identity(label);
  const affected = changed ? matrix.criteria.reduce((count, item) => count +
    (item.scores[index] != null ? 1 : 0) + (item.note.trim() ? 1 : 0), 0) : 0;
  const next: StudioMatrix = { ...matrix, options: matrix.options.map((item, position) => position === index ? label : item),
    criteria: matrix.criteria.map(item => changed ? { ...item, note: "", scores: item.scores.map((score, position) => position === index ? null : score) } : item) };
  return { next, changed, affected };
}

/** A new criterion needs fresh weights, scores and notes. */
export function renameStudioMatrixCriterion(matrix: StudioMatrix, index: number, label: string) {
  if (!Number.isInteger(index) || index < 0 || index >= matrix.criteria.length) throw new Error("Choose an existing criterion.");
  const item = matrix.criteria[index];
  const changed = identity(item.label) !== identity(label);
  const affected = changed ? item.scores.filter(score => score !== null).length + (item.note.trim() ? 1 : 0) + (item.weight !== 1 ? 1 : 0) : 0;
  const next: StudioMatrix = { ...matrix, criteria: matrix.criteria.map((entry, position) => position !== index ? entry :
    changed ? { ...entry, label, weight: 1, note: "", scores: entry.scores.map(() => null) } : { ...entry, label }) };
  return { next, changed, affected };
}
