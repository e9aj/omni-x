type Recovery = {
  goal_id: string; step_index: number; step_id: string; job_id: string;
  failure_category: string; attempts: number; proposal_sha256: string;
};

const checks: Record<string, string> = {
  cancelled: "Verify what remains after cancellation and report any uncertain effects before further action.",
  duplicate_criterion: "Define a distinct, verifiable deliverable that has not already been accepted.",
  deadline: "Verify the first unresolved check independently and report any remaining deadline blocker.",
  interrupted_restart: "Reconcile the saved state before work and report any effects that cannot be verified.",
  not_recorded_started: "Verify the current state first and report the remaining work with evidence.",
  execution_failed: "Identify the first unmet check, verify a distinct permitted approach and report any blocker.",
};
const secret = /(?:\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*\S+|\bbearer\s+[A-Za-z0-9._~+/-]{12,}|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,})/i;

/** Draft only from a currently displayed, exact failed-milestone review. */
export function goalRecoveryRevision(proposal: Recovery, expected: {
  goalId: string; stepId: string; jobId: string; index: number; criterion: string; replanCount: number;
}): string {
  if (!proposal || proposal.goal_id !== expected.goalId || proposal.step_id !== expected.stepId ||
      proposal.job_id !== expected.jobId || proposal.step_index !== expected.index ||
      !/^[a-f0-9]{64}$/.test(proposal.proposal_sha256) || !Number.isInteger(proposal.attempts) ||
      proposal.attempts < 1 || proposal.attempts >= 3 || !Number.isInteger(expected.replanCount) ||
      expected.replanCount < 0 || expected.replanCount >= 3 ||
      !Object.hasOwn(checks, proposal.failure_category) || typeof expected.criterion !== "string") {
    throw new Error("The exact recovery checkpoint is unavailable.");
  }
  const criterion = expected.criterion.trim();
  const check = checks[proposal.failure_category];
  const draft = `${criterion}\nRecovery check: ${check}`;
  if (!criterion || criterion.includes("\0") || secret.test(draft) || draft.length > 500 ||
      criterion.includes(`Recovery check: ${check}`)) {
    throw new Error("Revise the criterion manually to keep it distinct and within the 500-character limit.");
  }
  return draft;
}
