import assert from "node:assert/strict";
import test from "node:test";

import { goalPreviewEvidenceIssueMatches } from "./goal-preview-integrity.ts";

const goal = { state: "active", current_step: 1,
  steps: [{ state: "accepted" }, { state: "completed" }] };

test("active Goal preview accepts only earlier accepted evidence issues", () => {
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 0, status: "changed_or_missing" }, goal, "review_checkpoint"), true);
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 1, status: "changed_or_missing" }, goal, "review_checkpoint"), false);
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 0, status: "changed_or_missing" }, goal, "finished"), false);
});

test("completed Goal preview can warn about its final saved result", () => {
  const completed = { ...goal, state: "completed", steps: [{ state: "accepted" }, { state: "accepted" }] };
  assert.equal(goalPreviewEvidenceIssueMatches(null, completed, "finished"), true);
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 1, status: "legacy_owner_evidence" }, completed, "review_checkpoint"), true);
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 2, status: "changed_or_missing" }, completed, "review_checkpoint"), false);
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 1, status: "invented" }, completed, "review_checkpoint"), false);
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 1, status: "changed_or_missing" },
    { ...completed, steps: [{ state: "accepted" }, { state: "pending" }] }, "review_checkpoint"), false);
});
