import { readStudioMatrixImport, reviewedStudioMatrixImport, type ReviewedMatrixImport } from "./studio-matrix-import";
import { scoreStudioMatrix, validateStudioMatrix, type StudioMatrix } from "./studio-matrix";

type Change = { key: string; criterion: number; option: number | null; label: string; optionLabel: string | null; before: number; after: number };
export type MatrixCarryReview = { source: ReviewedMatrixImport; target: string; changes: Change[] };

/** Match exact names, allowing reordered options and criteria. Never copy notes or names. */
export function reviewMatrixCarry(source: ReviewedMatrixImport, target: StudioMatrix): MatrixCarryReview {
  const previous = reviewedStudioMatrixImport(source);
  const checked = validateStudioMatrix(target);
  if (previous.title !== checked.title) throw new Error("The snapshot and current matrix titles must match exactly.");
  const changes: Change[] = [];
  checked.criteria.forEach((criterion, index) => {
    const old = previous.criteria.find(item => item.label === criterion.label);
    if (!old) return;
    if (old.weight !== criterion.weight) changes.push({ key: `w:${index}`, criterion: index, option: null,
      label: criterion.label, optionLabel: null, before: criterion.weight, after: old.weight });
    checked.options.forEach((option, position) => {
      const oldPosition = previous.options.indexOf(option);
      if (oldPosition < 0) return;
      const before = criterion.scores[position] as number, after = old.scores[oldPosition] as number;
      if (before !== after) changes.push({ key: `s:${index}:${position}`, criterion: index, option: position,
        label: criterion.label, optionLabel: option, before, after });
    });
  });
  return { source, target: JSON.stringify(target), changes };
}

export function previewSelectedMatrixCarry(review: MatrixCarryReview, selected: string[], target: StudioMatrix) {
  if (review.target !== JSON.stringify(target)) throw new Error("The current matrix changed. Compare again.");
  const fresh = reviewMatrixCarry(review.source, target);
  if (JSON.stringify(fresh) !== JSON.stringify(review)) throw new Error("The comparison changed. Compare again.");
  if (!selected.length || new Set(selected).size !== selected.length || selected.some(key => !fresh.changes.some(change => change.key === key))) {
    throw new Error("Select only the displayed changes.");
  }
  const changes = fresh.changes.filter(change => selected.includes(change.key));
  const next: StudioMatrix = { ...target, options: [...target.options], criteria: target.criteria.map(item => ({ ...item, scores: [...item.scores] })) };
  for (const change of changes) {
    const criterion = next.criteria[change.criterion];
    if (change.option === null) criterion.weight = change.after;
    else criterion.scores[change.option] = change.after;
  }
  return { selected: [...selected], changes, before: scoreStudioMatrix(target), after: scoreStudioMatrix(next), next };
}

export async function applyReviewedMatrixCarry(
  review: MatrixCarryReview, preview: ReturnType<typeof previewSelectedMatrixCarry>,
  file: Pick<File, "name" | "size" | "arrayBuffer">, current: () => StudioMatrix, isCurrent: () => boolean,
): Promise<StudioMatrix> {
  if (!isCurrent()) throw new Error("The comparison is no longer active.");
  const source = await readStudioMatrixImport(file);
  if (!isCurrent()) throw new Error("The comparison is no longer active.");
  const fresh = reviewMatrixCarry(source, current());
  if (JSON.stringify(fresh) !== JSON.stringify(review)) throw new Error("The source or current matrix changed. Compare again.");
  const checked = previewSelectedMatrixCarry(fresh, preview.selected, current());
  if (JSON.stringify(checked) !== JSON.stringify(preview)) throw new Error("The selected changes changed. Preview again.");
  return checked.next;
}
