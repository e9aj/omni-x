import { scoreStudioMatrix, validateStudioMatrix, type StudioMatrix, type StudioMatrixScore } from "./studio-matrix";

function leaders(scores: StudioMatrixScore[]): string[] {
  const best = Math.max(...scores.map((item) => item.weighted));
  return scores.filter((item) => item.weighted === best).map((item) => item.option);
}

export function previewMatrixWeight(matrix: StudioMatrix, criterion: number, weight: number) {
  const checked = validateStudioMatrix(matrix);
  if (!Number.isSafeInteger(criterion) || criterion < 0 || criterion >= checked.criteria.length ||
      !Number.isSafeInteger(weight) || weight < 1 || weight > 5) throw new Error("Choose a criterion and a weight from 1 to 5.");
  const alternative = { ...checked, criteria: checked.criteria.map((item, index) => index === criterion ? { ...item, weight } : item) };
  const before = scoreStudioMatrix(checked), after = scoreStudioMatrix(alternative);
  return { source: JSON.stringify(matrix), criterion, weight, before, after, beforeLeaders: leaders(before), afterLeaders: leaders(after) };
}

export type MatrixWeightPreview = ReturnType<typeof previewMatrixWeight>;

export function reviewedMatrixWeight(preview: MatrixWeightPreview, matrix: StudioMatrix): { criterion: number; weight: number } {
  if (preview.source !== JSON.stringify(matrix)) throw new Error("The matrix changed. Preview the scenario again.");
  const verified = previewMatrixWeight(matrix, preview.criterion, preview.weight);
  if (JSON.stringify(verified) !== JSON.stringify(preview)) throw new Error("The scenario changed. Preview it again.");
  return { criterion: verified.criterion, weight: verified.weight };
}
