export type WorkflowFailureEvidence = {
  run_id: string; workflow_id: string; revision: string; started: number; finished: number;
  planned_steps: number; dependency_links: number;
  actions: Record<"agent" | "external_agent" | "integration" | "approval" | "text", number>;
};

const actions = ["agent", "external_agent", "integration", "approval", "text"] as const;
export function requireWorkflowFailureEvidence(raw: unknown, suggestion: {
  run_id: string; workflow_id: string; revision: string;
}): WorkflowFailureEvidence {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Saved evidence is unavailable.");
  const e = raw as WorkflowFailureEvidence;
  const count = (value: unknown, max: number) => Number.isSafeInteger(value) && Number(value) >= 0 && Number(value) <= max;
  if (Object.keys(e).sort().join(",") !== "actions,dependency_links,finished,planned_steps,revision,run_id,started,workflow_id" ||
      e.run_id !== suggestion.run_id || e.workflow_id !== suggestion.workflow_id || e.revision !== suggestion.revision ||
      !Number.isFinite(e.started) || e.started <= 0 || !Number.isFinite(e.finished) || e.finished < e.started ||
      !count(e.planned_steps, 100) || e.planned_steps < 1 || !count(e.dependency_links, 10000) ||
      !e.actions || typeof e.actions !== "object" || Object.keys(e.actions).sort().join(",") !== [...actions].sort().join(",") ||
      actions.some(action => !count(e.actions[action], 100)) ||
      actions.reduce((sum, action) => sum + e.actions[action], 0) !== e.planned_steps) {
    throw new Error("Saved evidence does not match this workflow suggestion.");
  }
  return e;
}

export function sameWorkflowFailureEvidence(a: WorkflowFailureEvidence, b: WorkflowFailureEvidence): boolean {
  return a.run_id === b.run_id && a.workflow_id === b.workflow_id && a.revision === b.revision &&
    a.started === b.started && a.finished === b.finished && a.planned_steps === b.planned_steps &&
    a.dependency_links === b.dependency_links && actions.every(action => a.actions[action] === b.actions[action]);
}
