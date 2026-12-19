import assert from "node:assert/strict";
import test from "node:test";

import { goalLegacyResultCanBeLinked, goalPreviewEvidenceIssueMatches } from "./goal-preview-integrity.ts";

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

test("legacy link review includes completed final milestone but never changed or future evidence", () => {
  const completed = { ...goal, state: "completed", steps: [{ state: "accepted" }, { state: "accepted" }] };
  assert.equal(goalLegacyResultCanBeLinked(completed, 1, "legacy_owner_evidence"), true);
  assert.equal(goalLegacyResultCanBeLinked(completed, 1, "changed_or_missing"), false);
  assert.equal(goalLegacyResultCanBeLinked({ ...completed, state: "cancelled" }, 1, "legacy_owner_evidence"), false);
  assert.equal(goalLegacyResultCanBeLinked(goal, 1, "legacy_owner_evidence"), false);
  assert.equal(goalLegacyResultCanBeLinked(goal, 0, "legacy_owner_evidence"), true);
});

test("impact warnings identify only accepted or currently completed milestones", () => {
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 0, status: "upstream_review_required" }, goal, "review_checkpoint"), true);
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 1, status: "upstream_review_required" }, goal, "review_checkpoint"), true);
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 1, status: "changed_or_missing" }, goal, "review_checkpoint"), false);
  assert.equal(goalPreviewEvidenceIssueMatches({ step_index: 1, status: "upstream_review_required" },
    { ...goal, steps: [{ state: "accepted" }, { state: "pending" }] }, "review_checkpoint"), false);
});
