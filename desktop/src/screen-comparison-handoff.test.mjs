import assert from "node:assert/strict";
import test from "node:test";
import { confirmScreenComparisonHandoff, prepareScreenComparisonHandoff, screenComparisonHasPrivatePatterns }
  from "./screen-comparison-handoff.ts";

test("full and selected reports scan only the changed lines they include", () => {
  const before = "Status\ncontact@example.com\nOld";
  const after = "Status\nNew";
  const full = prepareScreenComparisonHandoff(before, after, null);
  assert.equal(full.counts.email, 1);
  assert.equal(screenComparisonHasPrivatePatterns(full), true);
  const selected = prepareScreenComparisonHandoff(before, after, [2]);
  assert.equal(screenComparisonHasPrivatePatterns(selected), false);
  assert.ok(!selected.report.includes("contact@example.com"));
  assert.equal(confirmScreenComparisonHandoff(selected, before, after, [2]), true);
});

test("changed snapshots, selection and report cannot reuse a review", () => {
  const review = prepareScreenComparisonHandoff("Old", "New", [1]);
  assert.equal(confirmScreenComparisonHandoff(review, "Old", "Changed", [1]), false);
  assert.equal(confirmScreenComparisonHandoff(review, "Old", "New", [0]), false);
  assert.equal(confirmScreenComparisonHandoff({ ...review, report: "Changed" }, "Old", "New", [1]), false);
  assert.equal(confirmScreenComparisonHandoff({ ...review, counts: { ...review.counts, email: 1 } }, "Old", "New", [1]), false);
  assert.throws(() => prepareScreenComparisonHandoff("Same", "Same", null));
  assert.throws(() => prepareScreenComparisonHandoff("Old", "New", [9]));
});

test("possible credentials and tokens are flagged without including their values in counts", () => {
  const review = prepareScreenComparisonHandoff("Old", "password=synthetic-value\nsk-abcdefghijklmnop", null);
  assert.equal(review.counts.credential, 1);
  assert.equal(review.counts.token, 1);
  assert.deepEqual(Object.keys(review.counts).sort(), ["credential", "email", "token"]);
});
