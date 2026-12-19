type SavedGoal = { state: string; current_step: number; steps: Array<{ state: string }> };
type EvidenceIssue = { step_index: number; status: string } | null;

/** Check a read-only evidence warning against the exact saved Goal card. */
export function goalPreviewEvidenceIssueMatches(issue: EvidenceIssue, goal: SavedGoal, nextAction: string): boolean {
  if (issue === null) return true;
  const lastAccepted = goal.state === "completed" ? goal.current_step : goal.current_step - 1;
  const currentImpact = issue.status === "upstream_review_required" && issue.step_index === goal.current_step &&
    goal.steps[issue.step_index]?.state === "completed";
  return Number.isSafeInteger(issue?.step_index) && issue.step_index >= 0 &&
    (currentImpact || issue.step_index <= lastAccepted && goal.steps[issue.step_index]?.state === "accepted") &&
    ["legacy_owner_evidence", "changed_or_missing", "upstream_review_required"].includes(issue.status) &&
    nextAction === "review_checkpoint";
}

/** Show owner rebind only where the backend can link an accepted legacy step. */
export function goalLegacyResultCanBeLinked(goal: SavedGoal, stepIndex: number, status: string): boolean {
  if (!Number.isSafeInteger(stepIndex) || stepIndex < 0 || !Number.isSafeInteger(goal.current_step)) return false;
  if (!(["active", "paused", "completed"].includes(goal.state)) || status !== "legacy_owner_evidence") return false;
  if (goal.steps[stepIndex]?.state !== "accepted") return false;
  return stepIndex < goal.current_step || (goal.state === "completed" && stepIndex === goal.current_step);
}
