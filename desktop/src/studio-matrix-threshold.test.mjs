import assert from "node:assert/strict";
import test from "node:test";
import { matrixScoreThreshold, previewThresholdScore, applyThresholdScore } from "./studio-matrix-threshold.ts";

const matrix = { title: "Fixture", options: ["A", "B", "C"], criteria: [
  { label: "Speed", weight: 2, scores: [3, 4, 2], note: "" },
  { label: "Quality", weight: 1, scores: [2, 2, 2], note: "" },
] };

test("thresholds enumerate exact ties and sole leads without editing", () => {
  const original = structuredClone(matrix);
  const result = matrixScoreThreshold(matrix, 0, 0);
  assert.equal(result.competitor, 10);
  assert.equal(result.tie, 4);
  assert.equal(result.atLeastTie, 4);
  assert.equal(result.soleLead, 5);
  assert.deepEqual(result.possibilities.map(item => item.total), [2, 4, 6, 8, 10, 12]);
  const preview = previewThresholdScore(result, matrix, result.tie);
  assert.deepEqual(preview.afterLeaders, ["A", "B"]);
  assert.deepEqual(applyThresholdScore(preview, matrix), { criterion: 0, scores: [4, 4, 2] });
  assert.deepEqual(matrix, original);
});

test("unreachable and already-leading options are reported accurately", () => {
  const heavy = { ...matrix, criteria: [
    { label: "Speed", weight: 1, scores: [0, 5, 0], note: "" },
    { label: "Quality", weight: 5, scores: [0, 5, 0], note: "" },
  ] };
  assert.equal(matrixScoreThreshold(heavy, 0, 0).atLeastTie, null);
  assert.equal(matrixScoreThreshold(heavy, 0, 0).soleLead, null);
  const leading = matrixScoreThreshold(heavy, 0, 1);
  assert.equal(leading.atLeastTie, 0);
  assert.equal(leading.soleLead, 0);
  assert.equal(leading.tie, null);
});

test("changed or incomplete matrices and tampered previews fail closed", () => {
  const result = matrixScoreThreshold(matrix, 0, 0);
  const changed = { ...matrix, title: "Changed" };
  assert.throws(() => previewThresholdScore(result, changed, 4), /changed/);
  assert.throws(() => previewThresholdScore({ ...result, tie: 5 }, matrix, 5), /changed/);
  const preview = previewThresholdScore(result, matrix, 4);
  assert.throws(() => applyThresholdScore(preview, changed), /changed/);
  assert.throws(() => applyThresholdScore({ ...preview, score: 5 }, matrix), /changed/);
  assert.throws(() => matrixScoreThreshold(matrix, -1, 0));
  assert.throws(() => matrixScoreThreshold({ ...matrix, criteria: [
    { ...matrix.criteria[0], scores: [null, 4, 2] },
  ] }, 0, 0));
});
