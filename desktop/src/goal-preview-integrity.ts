type SavedGoal = { state: string; current_step: number; steps: Array<{ state: string }> };
type EvidenceIssue = { step_index: number; status: string } | null;

/** Check a read-only evidence warning against the exact saved Goal card. */
export function goalPreviewEvidenceIssueMatches(issue: EvidenceIssue, goal: SavedGoal, nextAction: string): boolean {
  if (issue === null) return true;
  const lastAccepted = goal.state === "completed" ? goal.current_step : goal.current_step - 1;
  return Number.isSafeInteger(issue?.step_index) && issue.step_index >= 0 && issue.step_index <= lastAccepted &&
    goal.steps[issue.step_index]?.state === "accepted" &&
    ["legacy_owner_evidence", "changed_or_missing"].includes(issue.status) &&
    nextAction === "review_checkpoint";
}
