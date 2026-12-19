export type GoalCheckBinding = { goalId: string; stepId: string; jobId: string; digest: string };
export type GoalCheckInput = { pointer: string; expected: string };
export type GoalCheckStatus = "matched" | "different" | "path_missing" | "not_valid_json";

export function requireGoalJsonCheck(response: unknown, binding: GoalCheckBinding): GoalCheckStatus {
  const envelope = response as { check?: Record<string, unknown> } | null;
  const check = envelope?.check;
  if (!check || check.goal_id !== binding.goalId || check.step_id !== binding.stepId || check.job_id !== binding.jobId ||
      check.result_sha256 !== binding.digest || check.method !== "local_json_pointer_check_no_execution" ||
      typeof check.status !== "string" || !["matched", "different", "path_missing", "not_valid_json"].includes(check.status)) {
    throw new Error("The saved result check does not match the reviewed result.");
  }
  return check.status as GoalCheckStatus;
}

export function goalCheckEvidence(binding: GoalCheckBinding, inputs: GoalCheckInput[], results: GoalCheckStatus[]): string | null {
  if (!/^[0-9a-f]{64}$/.test(binding.digest) || inputs.length < 2 || inputs.length > 6 || results.length !== inputs.length ||
      results.some((status) => status !== "matched") || new Set(inputs.map((item) => item.pointer)).size !== inputs.length ||
      inputs.some((item) => item.pointer.length > 300 || (item.pointer !== "" && !item.pointer.startsWith("/")) ||
        /~(?![01])|[\x00-\x1f]/.test(item.pointer) || !item.expected.trim() || item.expected.length > 1000 || /[\x00-\x1f]/.test(item.expected))) return null;
  const lines = inputs.map((item) => `${JSON.stringify(item.pointer)} matched ${item.expected.trim()}`);
  const evidence = `Local JSON checks: ${lines.join("; ")}. Saved result SHA-256: ${binding.digest}. This checks the saved output only.`;
  return evidence.length <= 2000 ? evidence : null;
}
