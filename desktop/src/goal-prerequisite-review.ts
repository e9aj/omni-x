type GoalStep = { id: string; state: string; criterion_ids: string[]; depends_on?: string[]; job_id?: string | null; attempts: number;
  evidence?: string | null; accepted_at?: number | null; prior_job_ids?: string[];
  task_state?: string | null; recovery_review?: object; deferred_recovery_reviews?: object[]; replan_count?: number };
type Goal = { state: string; current_step: number; steps: GoalStep[];
  acceptance_criteria: Array<{ id: string; text: string }> };

/** Untouched milestones and the exact settled current failure can gain a prerequisite. */
export function goalPrerequisiteTargets(goal: Goal): string[] {
  if (goal.state !== "paused" || !Number.isSafeInteger(goal.current_step) ||
      goal.current_step < 0 || goal.steps.length >= 10) return [];
  return goal.steps.flatMap((step, index) => {
    const settledCurrent = index === goal.current_step && ["pending", "running"].includes(step.state) &&
      !!step.job_id && ["failed", "cancelled"].includes(step.task_state ?? "") &&
      Number.isSafeInteger(step.attempts) && step.attempts >= 1 && step.attempts < 3 &&
      Number.isSafeInteger(step.replan_count ?? 0) && (step.replan_count ?? 0) < 3 &&
      !step.evidence && step.accepted_at == null;
    const untouched = index >= goal.current_step && step.state === "pending" && step.job_id == null &&
    step.attempts === 0 && !step.evidence && step.accepted_at == null &&
    !step.prior_job_ids?.length && !step.recovery_review && !step.replan_count;
    return settledCurrent || untouched ? [step.id] : [];
  });
}

/** Only an untouched future milestone in a paused plan may lose an edge. */
export function goalRemovableDependencies(goal: Goal, targetId: string): string[] {
  const index = goal.steps.findIndex((step) => step.id === targetId);
  const target = goal.steps[index];
  if (goal.state !== "paused" || !Number.isSafeInteger(goal.current_step) || index <= goal.current_step ||
      !target || target.state !== "pending" || target.job_id != null || target.attempts !== 0 ||
      target.evidence || target.accepted_at != null || target.prior_job_ids?.length || target.recovery_review || target.replan_count) return [];
  return (target.depends_on ?? []).filter((id) => goal.steps.slice(0, index).some((step) => step.id === id));
}

export function goalDependencyRemovalReceiptMatches(before: Goal, after: Goal, targetId: string, dependencyId: string): boolean {
  if (!goalRemovableDependencies(before, targetId).includes(dependencyId) || after.state !== "paused" ||
      after.current_step !== before.current_step || after.steps.length !== before.steps.length ||
      after.acceptance_criteria.length !== before.acceptance_criteria.length) return false;
  return before.steps.every((step, index) => {
    const saved = after.steps[index];
    const expected = (step.depends_on ?? []).filter((id) => step.id !== targetId || id !== dependencyId);
    return saved.id === step.id && saved.state === step.state && saved.job_id === step.job_id &&
      saved.criterion_ids.join(":") === step.criterion_ids.join(":") &&
      (saved.depends_on ?? []).join(":") === expected.join(":") &&
      after.acceptance_criteria[index].id === before.acceptance_criteria[index].id &&
      after.acceptance_criteria[index].text === before.acceptance_criteria[index].text;
  });
}

/** Confirm the backend inserted one reviewed step and retained every saved ID. */
export function goalPrerequisiteReceiptMatches(before: Goal, after: Goal, targetId: string,
                                               criterion: string): boolean {
  const position = before.steps.findIndex((step) => step.id === targetId);
  if (!goalPrerequisiteTargets(before).includes(targetId) || position < 0 || after.state !== "paused" || after.current_step !== before.current_step ||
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
    after.steps.filter((_, index) => index !== position).every((saved, index) => {
      const old = before.steps[index];
      const movedReview = old.id === targetId && !!old.recovery_review;
      const expectedDependencies = [...(old.depends_on ?? []), ...(old.id === targetId ? [inserted.id] : [])];
      const expectedHistory = [...(old.deferred_recovery_reviews ?? []), ...(movedReview ? [old.recovery_review] : [])];
      return saved.id === old.id && saved.state === old.state && (saved.job_id ?? null) === (old.job_id ?? null) &&
        saved.attempts === old.attempts && (saved.evidence ?? null) === (old.evidence ?? null) &&
        (saved.accepted_at ?? null) === (old.accepted_at ?? null) &&
        JSON.stringify(saved.criterion_ids) === JSON.stringify(old.criterion_ids) &&
        JSON.stringify(saved.prior_job_ids ?? []) === JSON.stringify(old.prior_job_ids ?? []) &&
        JSON.stringify(saved.depends_on ?? []) === JSON.stringify(expectedDependencies) &&
        JSON.stringify(saved.recovery_review ?? null) === JSON.stringify(movedReview ? null : old.recovery_review ?? null) &&
        JSON.stringify(saved.deferred_recovery_reviews ?? []) === JSON.stringify(expectedHistory);
    }) && after.acceptance_criteria.filter((_, index) => index !== position).every((item, index) =>
      item.id === before.acceptance_criteria[index].id && item.text === before.acceptance_criteria[index].text);
}
