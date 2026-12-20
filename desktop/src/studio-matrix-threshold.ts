import { scoreStudioMatrix, validateStudioMatrix, type StudioMatrix } from "./studio-matrix.ts";
import { previewMatrixScore, reviewedMatrixScore, type MatrixScorePreview } from "./studio-matrix-score-scenario.ts";

/** Enumerate the six allowed scores with all other inputs held fixed. */
export function matrixScoreThreshold(matrix: StudioMatrix, criterion: number, option: number) {
  const checked = validateStudioMatrix(matrix);
  if (!Number.isSafeInteger(criterion) || criterion < 0 || criterion >= checked.criteria.length ||
      !Number.isSafeInteger(option) || option < 0 || option >= checked.options.length) {
    throw new Error("Choose an existing criterion and option.");
  }
  const totals = scoreStudioMatrix(checked);
  const competitor = Math.max(...totals.filter((_, index) => index !== option).map(item => item.weighted));
  const current = checked.criteria[criterion].scores[option] as number;
  const weight = checked.criteria[criterion].weight;
  const fixed = totals[option].weighted - current * weight;
  const possibilities = Array.from({ length: 6 }, (_, score) => ({ score, total: fixed + score * weight }));
  return { source: JSON.stringify(matrix), criterion, option, current, competitor, possibilities,
    tie: possibilities.find(item => item.total === competitor)?.score ?? null,
    atLeastTie: possibilities.find(item => item.total >= competitor)?.score ?? null,
    soleLead: possibilities.find(item => item.total > competitor)?.score ?? null };
}

export type MatrixThreshold = ReturnType<typeof matrixScoreThreshold>;

export function previewThresholdScore(threshold: MatrixThreshold, matrix: StudioMatrix, score: number): MatrixScorePreview {
  const exact = matrixScoreThreshold(matrix, threshold.criterion, threshold.option);
  if (JSON.stringify(exact) !== JSON.stringify(threshold)) throw new Error("The matrix changed. Analyse thresholds again.");
  return previewMatrixScore(matrix, threshold.criterion, threshold.option, score);
}

export function applyThresholdScore(preview: MatrixScorePreview, matrix: StudioMatrix) {
  return reviewedMatrixScore(preview, matrix);
}
