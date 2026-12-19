import assert from "node:assert/strict";
import test from "node:test";

import { goalDependencyRemovalReceiptMatches, goalPrerequisiteReceiptMatches, goalPrerequisiteTargets, goalRemovableDependencies } from "./goal-prerequisite-review.ts";

const pending = (id, criterionId) => ({ id, state: "pending", criterion_ids: [criterionId], job_id: null, attempts: 0 });
const accepted = { id: "first", state: "accepted", criterion_ids: ["first-criterion"], job_id: "saved-job", attempts: 1 };
const paused = { state: "paused", current_step: 1,
  steps: [accepted, pending("second", "second-criterion"), pending("third", "third-criterion")],
  acceptance_criteria: [{ id: "first-criterion", text: "First" }, { id: "second-criterion", text: "Second" },
    { id: "third-criterion", text: "Third" }] };

test("dependency removal requires an untouched future milestone and exact receipt", () => {
  const before = { ...paused, steps: [accepted, pending("second", "second-criterion"),
    { ...pending("third", "third-criterion"), depends_on: ["first", "second"] }] };
  assert.deepEqual(goalRemovableDependencies(before, "third"), ["first", "second"]);
  assert.deepEqual(goalRemovableDependencies({ ...before, state: "active" }, "third"), []);
  assert.deepEqual(goalRemovableDependencies(before, "second"), []);
  const after = { ...before, steps: [before.steps[0], before.steps[1], { ...before.steps[2], depends_on: ["second"] }] };
  assert.equal(goalDependencyRemovalReceiptMatches(before, after, "third", "first"), true);
  assert.equal(goalDependencyRemovalReceiptMatches(before, after, "third", "second"), false);
  assert.equal(goalDependencyRemovalReceiptMatches(before, { ...after, state: "active" }, "third", "first"), false);
});

test("prerequisite review offers only untouched milestones in a paused bounded plan", () => {
  assert.deepEqual(goalPrerequisiteTargets(paused), ["second", "third"]);
  assert.deepEqual(goalPrerequisiteTargets({ ...paused, state: "active" }), []);
  assert.deepEqual(goalPrerequisiteTargets({ ...paused, steps: [...paused.steps, ...Array(7).fill(pending("x", "x"))] }), []);
  assert.deepEqual(goalPrerequisiteTargets({ ...paused, steps: [accepted, { ...pending("second", "second-criterion"), attempts: 1 }, pending("third", "third-criterion")] }), ["third"]);
});

test("prerequisite receipt retains exact saved order and inserts one new criterion", () => {
  const inserted = pending("new-prerequisite", "new-criterion");
  const after = { ...paused,
    steps: [accepted, inserted, { ...paused.steps[1], depends_on: [inserted.id] }, paused.steps[2]],
    acceptance_criteria: [paused.acceptance_criteria[0], { id: "new-criterion", text: "Check attribution" },
      paused.acceptance_criteria[1], paused.acceptance_criteria[2]] };
  assert.equal(goalPrerequisiteReceiptMatches(paused, after, "second", "Check attribution"), true);
  assert.equal(goalPrerequisiteReceiptMatches(paused, { ...after, steps: [accepted, inserted, paused.steps[1], paused.steps[2]] }, "second", "Check attribution"), false);
  assert.equal(goalPrerequisiteReceiptMatches(paused, { ...after, state: "active" }, "second", "Check attribution"), false);
  assert.equal(goalPrerequisiteReceiptMatches(paused, { ...after, steps: [accepted, inserted, paused.steps[2], paused.steps[1]] }, "second", "Check attribution"), false);
  assert.equal(goalPrerequisiteReceiptMatches(paused, { ...after, acceptance_criteria: [paused.acceptance_criteria[0], { id: "new-criterion", text: "Changed" }, paused.acceptance_criteria[1], paused.acceptance_criteria[2]] }, "second", "Check attribution"), false);
});

test("settled current failure can gain a prerequisite without losing its review or job", () => {
  const review = { step_id: "second", job_id: "failed-job", proposal_sha256: "old" };
  const failed = { ...paused.steps[1], state: "running", job_id: "failed-job", task_state: "failed",
    attempts: 1, recovery_review: review };
  const before = { ...paused, steps: [accepted, failed, paused.steps[2]] };
  assert.deepEqual(goalPrerequisiteTargets(before), ["second", "third"]);
  assert.deepEqual(goalPrerequisiteTargets({ ...before, steps: [accepted, { ...failed, task_state: "running" },
    { ...failed, id: "third" }] }), []);
  assert.deepEqual(goalPrerequisiteTargets({ ...before, steps: [accepted, { ...failed, attempts: 3 }, paused.steps[2]] }), ["third"]);
  const inserted = pending("new-prerequisite", "new-criterion");
  const { recovery_review, ...retained } = failed;
  const after = { ...before, steps: [accepted, inserted, { ...retained, depends_on: [inserted.id],
    deferred_recovery_reviews: [recovery_review] }, paused.steps[2]],
    acceptance_criteria: [paused.acceptance_criteria[0], { id: "new-criterion", text: "Check input" },
      paused.acceptance_criteria[1], paused.acceptance_criteria[2]] };
  assert.equal(goalPrerequisiteReceiptMatches(before, after, "second", "Check input"), true);
  assert.equal(goalPrerequisiteReceiptMatches(before, { ...after, steps: [accepted, inserted,
    { ...after.steps[2], job_id: "different-job" }, paused.steps[2]] }, "second", "Check input"), false);
  assert.equal(goalPrerequisiteReceiptMatches(before, { ...after, steps: [accepted, inserted,
    { ...after.steps[2], deferred_recovery_reviews: [] }, paused.steps[2]] }, "second", "Check input"), false);
});
