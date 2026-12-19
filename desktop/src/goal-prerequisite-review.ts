type GoalStep = { id: string; state: string; criterion_ids: string[]; depends_on?: string[]; job_id?: string | null; attempts: number;
  evidence?: string | null; accepted_at?: number | null; prior_job_ids?: string[];
  recovery_review?: object; replan_count?: number };
type Goal = { state: string; current_step: number; steps: GoalStep[];
  acceptance_criteria: Array<{ id: string; text: string }> };

/** Only untouched milestones in a paused plan can receive a new prerequisite. */
export function goalPrerequisiteTargets(goal: Goal): string[] {
  if (goal.state !== "paused" || !Number.isSafeInteger(goal.current_step) ||
      goal.current_step < 0 || goal.steps.length >= 10) return [];
  return goal.steps.flatMap((step, index) =>
    index >= goal.current_step && step.state === "pending" && step.job_id == null &&
    step.attempts === 0 && !step.evidence && step.accepted_at == null &&
    !step.prior_job_ids?.length && !step.recovery_review && !step.replan_count ? [step.id] : []);
}

/** Confirm the backend inserted one reviewed step and retained every saved ID. */
export function goalPrerequisiteReceiptMatches(before: Goal, after: Goal, targetId: string,
                                               criterion: string): boolean {
  const position = before.steps.findIndex((step) => step.id === targetId);
  if (position < 0 || after.state !== "paused" || after.current_step !== before.current_step ||
      after.steps.length !== before.steps.length + 1 ||
      after.acceptance_criteria.length !== before.acceptance_criteria.length + 1) return false;
  const originalIds = before.steps.map((step) => step.id);
  const inserted = after.steps[position];
  const target = after.steps[position + 1];
  const insertedCriterion = after.acceptance_criteria[position];
  return inserted?.state === "pending" && inserted.job_id == null && inserted.attempts === 0 &&
    inserted.id !== targetId && !originalIds.includes(inserted.id) &&
    target?.id === targetId && target.depends_on?.includes(inserted.id) === true &&
    inserted.criterion_ids.length === 1 && inserted.criterion_ids[0] === insertedCriterion?.id &&
    insertedCriterion.text === criterion.trim() &&
    after.steps.filter((_, index) => index !== position).map((step) => step.id).join(":") === originalIds.join(":") &&
    after.acceptance_criteria.filter((_, index) => index !== position).map((item) => item.id).join(":") ===
      before.acceptance_criteria.map((item) => item.id).join(":");
}
