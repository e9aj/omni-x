import assert from "node:assert/strict";
import test from "node:test";
import { previewMatrixScore, reviewedMatrixScore } from "./studio-matrix-score-scenario.ts";

const matrix = { title: "Fixture", options: ["A", "B"], criteria: [
  { label: "Speed", weight: 2, scores: [3, 4], note: "" },
  { label: "Quality", weight: 1, scores: [2, 2], note: "" },
] };

test("score scenario compares totals and ties without mutating the editor", () => {
  const original = structuredClone(matrix);
  const preview = previewMatrixScore(matrix, 0, 0, 4);
  assert.deepEqual(preview.before.map((item) => item.weighted), [8, 10]);
  assert.deepEqual(preview.after.map((item) => item.weighted), [10, 10]);
  assert.deepEqual(preview.beforeLeaders, ["B"]);
  assert.deepEqual(preview.afterLeaders, ["A", "B"]);
  assert.deepEqual(reviewedMatrixScore(preview, matrix), { criterion: 0, scores: [4, 4] });
  assert.deepEqual(matrix, original);
});

test("changed, invalid or tampered scenarios cannot be applied", () => {
  const preview = previewMatrixScore(matrix, 1, 1, 5);
  assert.throws(() => reviewedMatrixScore(preview, { ...matrix, title: "Changed" }), /changed/);
  assert.throws(() => reviewedMatrixScore({ ...preview, afterLeaders: ["A"] }, matrix), /changed/);
  for (const args of [[-1, 0, 1], [0, 2, 1], [0, 0, 6], [0, 0, 1.5]]) {
    assert.throws(() => previewMatrixScore(matrix, ...args));
  }
  assert.throws(() => previewMatrixScore({ ...matrix, criteria: [] }, 0, 0, 1));
});
