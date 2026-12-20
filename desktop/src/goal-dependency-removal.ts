import { goalDependencyHandoff, goalDependencyImpact } from "./goal-dependency-impact";

export type RemovalStep = { id: string; title: string; state: string; attempts: number; job_id?: string | null;
  depends_on?: string[]; evidence?: string | null; accepted_at?: number | null; prior_job_ids?: string[];
  recovery_review?: object; replan_count?: number; _start_intent?: unknown; _retry_restore?: unknown };

export function removableGoalLinks(steps: RemovalStep[], cursor: number): Array<{ target: string; source: string }> {
  if (!Number.isSafeInteger(cursor) || cursor < 0 || cursor >= steps.length || !steps.length) throw new Error("Invalid goal cursor.");
  goalDependencyImpact(steps, steps[0].id);
  return steps.flatMap((step, index) => index > cursor && step.state === "pending" && step.attempts === 0 &&
    step.job_id == null && step.evidence == null && step.accepted_at == null && !step.prior_job_ids?.length &&
    !step.recovery_review && !step.replan_count && !step._start_intent && !step._retry_restore
    ? (step.depends_on ?? []).map(source => ({ target: step.id, source })) : []);
}

/** Review the exact edge and evidence handoff without modifying the saved plan. */
export function previewGoalLinkRemoval(steps: RemovalStep[], cursor: number, target: string, source: string) {
  if (!removableGoalLinks(steps, cursor).some(link => link.target === target && link.source === source)) {
    throw new Error("Only untouched future links can be removed.");
  }
  const changed = steps.map(step => step.id === target
    ? { ...step, depends_on: (step.depends_on ?? []).filter(id => id !== source) } : step);
  const affected = [target, ...goalDependencyImpact(steps, target).map(item => item.stepId)];
  const handoffs = affected.map(id => ({ id, before: goalDependencyHandoff(steps, id), after: goalDependencyHandoff(changed, id) }))
    .filter(item => item.id === target || JSON.stringify(item.before) !== JSON.stringify(item.after));
  return { target, source, cursor, stepIds: steps.map(step => step.id),
    dependencies: [...(steps.find(step => step.id === target)?.depends_on ?? [])], handoffs,
    snapshot: JSON.stringify([cursor, steps.map(step => [step.id, step.title, step.state, step.attempts,
      step.job_id, step.depends_on, step.evidence, step.accepted_at, step.prior_job_ids, step.recovery_review,
      step.replan_count, step._start_intent, step._retry_restore])]) };
}

export function matchesGoalLinkRemoval(review: ReturnType<typeof previewGoalLinkRemoval>, steps: RemovalStep[], cursor: number): boolean {
  try {
    const current = previewGoalLinkRemoval(steps, cursor, review.target, review.source);
    return current.snapshot === review.snapshot && JSON.stringify(current) === JSON.stringify(review);
  } catch { return false; }
}
