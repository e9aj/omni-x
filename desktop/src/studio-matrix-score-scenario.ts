import { scoreStudioMatrix, validateStudioMatrix, type StudioMatrix, type StudioMatrixScore } from "./studio-matrix.ts";

function leaders(scores: StudioMatrixScore[]): string[] {
  const best = Math.max(...scores.map((item) => item.weighted));
  return scores.filter((item) => item.weighted === best).map((item) => item.option);
}

/** Preview one user-entered score change without mutating the matrix. */
export function previewMatrixScore(matrix: StudioMatrix, criterion: number, option: number, score: number) {
  const checked = validateStudioMatrix(matrix);
  if (!Number.isSafeInteger(criterion) || criterion < 0 || criterion >= checked.criteria.length ||
      !Number.isSafeInteger(option) || option < 0 || option >= checked.options.length ||
      !Number.isSafeInteger(score) || score < 0 || score > 5) throw new Error("Choose a criterion, option and score from 0 to 5.");
  const alternative = { ...checked, criteria: checked.criteria.map((item, index) => index === criterion
    ? { ...item, scores: item.scores.map((value, position) => position === option ? score : value) } : item) };
  const before = scoreStudioMatrix(checked), after = scoreStudioMatrix(alternative);
  return { source: JSON.stringify(matrix), criterion, option, score, before, after,
    beforeLeaders: leaders(before), afterLeaders: leaders(after) };
}

export type MatrixScorePreview = ReturnType<typeof previewMatrixScore>;

export function reviewedMatrixScore(preview: MatrixScorePreview, matrix: StudioMatrix): { criterion: number; scores: Array<number | null> } {
  if (preview.source !== JSON.stringify(matrix)) throw new Error("The matrix changed. Preview the score scenario again.");
  const verified = previewMatrixScore(matrix, preview.criterion, preview.option, preview.score);
  if (JSON.stringify(verified) !== JSON.stringify(preview)) throw new Error("The score scenario changed. Preview it again.");
  return { criterion: verified.criterion, scores: matrix.criteria[verified.criterion].scores.map((value, index) => index === verified.option ? verified.score : value) };
}
