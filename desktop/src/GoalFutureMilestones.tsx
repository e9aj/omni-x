import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { GoalDependencyAddition } from "./GoalDependencyAddition";
import { GoalFailedCheckReview } from "./GoalFailedCheckReview";
import { GoalDependencyImpact } from "./GoalDependencyImpact";
import { GoalFutureRevision } from "./GoalFutureRevision";
import { GoalHandoffReview } from "./GoalHandoffReview";
import { GoalSuccessorDraft } from "./GoalSuccessorDraft";

type Step = { id: string; title: string; state: string; job_id?: string | null; attempts: number; depends_on?: string[];
  task_state?: string | null;
  automatic_json_check?: object;
  automatic_tree_review?: string;
  removed_milestones?: Array<{ step: { id: string; title: string }; criterion: { text: string }; reason: string; restored_at?: number }> };

export function GoalFutureMilestones<T extends { id: string }>({ goalId, state, cursor, steps, connected, onSaved, onCreated }: {
  goalId: string; state: string; cursor: number; steps: Step[]; connected: boolean; onSaved: (goal: T) => void;
  onCreated?: (goal: T) => void;
}) {
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const archive = steps[0]?.removed_milestones ?? [];
  const candidates = steps.filter((step, index) => index > cursor && step.state === "pending" && !step.job_id && !step.attempts &&
    !steps.some((other) => other.depends_on?.includes(step.id)));
  const restorable = archive.filter((entry) => !entry.restored_at);
  const current = steps[cursor];
  const handoffReview = (state === "draft" || state === "paused") && current?.state === "pending" && !current.job_id ?
    <GoalHandoffReview key={`${goalId}:${current.id}:${state}:${steps.map(s => s.id).join(",")}`}
      goalId={goalId} index={cursor} steps={steps} state={state} connected={connected} /> : null;
  const treeReview = state === "paused" && current?.state === "completed" && current.automatic_tree_review ?
    <p role="status">Automatic verification paused because the specialist tree {current.automatic_tree_review === "failed" ?
      "contains a failed or cancelled task" : "could not be verified within the safety limits"}. Review the saved specialist results before accepting evidence manually.</p> : null;
  const checkReview = (state === "active" || state === "paused") && current?.state === "completed" &&
    current.job_id && current.automatic_json_check ? <GoalFailedCheckReview key={`${goalId}:${current.id}:${current.job_id}`}
      goalId={goalId} index={cursor} stepId={current.id} jobId={current.job_id} connected={connected} onSaved={onSaved} /> : null;
  if (state === "draft") return <>{handoffReview}<GoalDependencyAddition goalId={goalId} state={state} cursor={cursor}
    steps={steps} connected={connected} onSaved={onSaved} /></>;
  if (state !== "paused" && !archive.length) return <>{treeReview}{checkReview}</>;

  async function update(id: string, restore: boolean) {
    if (!connected || busy || state !== "paused" || (!restore && (!candidates.some((step) => step.id === id) || reason.trim().length < 20))) return;
    if (!window.confirm(restore ? "Restore this milestone at the end of the paused plan? It will require fresh automatic-verification approval." :
      "Archive this untouched milestone and its criterion? The reason and original plan entry will be retained. Resume remains separate.")) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ goal: T; task_id: null; continued: false }>("backend_goal_future_milestone", {
        id: goalId, expectedCurrentStep: cursor, expectedStepIds: steps.map((step) => step.id), targetStepId: id,
        ownerNote: restore ? null : reason.trim(), restore,
      });
      if (result?.goal?.id !== goalId || result.task_id !== null || result.continued !== false) throw new Error();
      onSaved(result.goal); setTarget(""); setReason(""); setNotice(restore ? "Milestone restored at the end of the plan." : "Milestone archived. No task was started.");
    } catch { setNotice("The plan could not be changed. Reload the goal and check dependencies and prior evidence."); }
    finally { setBusy(false); }
  }

  return <>{treeReview}{checkReview}{handoffReview}<section className="candidate" aria-label="Review future milestones">
    <h4>Review future milestones</h4>
    <p className="muted">Only untouched, unreferenced future work can be archived while paused. Completed evidence and budgets remain unchanged.</p>
    {state === "paused" && current?.job_id && ["failed", "cancelled"].includes(current.task_state ?? "") && onCreated &&
      <GoalSuccessorDraft key={`${goalId}:${current.id}:${current.job_id}`} goalId={goalId} connected={connected}
        onCreated={(draft) => onCreated(draft as unknown as T)} />}
    {state === "paused" && <GoalDependencyImpact steps={steps} />}
    {state === "paused" && <GoalFutureRevision goalId={goalId} cursor={cursor} steps={steps} connected={connected} onSaved={onSaved} />}
    <GoalDependencyAddition goalId={goalId} state={state} cursor={cursor} steps={steps} connected={connected} onSaved={onSaved} />
    {state === "paused" && <>
      {candidates.length > 0 ? <>
        <label>Future milestone<select value={target} onChange={(event) => setTarget(event.target.value)}>
          <option value="">Select a milestone</option>{candidates.map((step) => <option key={step.id} value={step.id}>{step.title}</option>)}
        </select></label>
        <label>Reason for removing work<textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
        <button type="button" disabled={!connected || busy || !target || reason.trim().length < 20} onClick={() => void update(target, false)}>Review and archive milestone</button>
      </> : <p className="muted">No unreferenced untouched future milestones are available.</p>}
    </>}
    {archive.length > 0 && <ul>{archive.map((entry, index) => <li key={`${entry.step.id}:${index}`}>
      <strong>{entry.step.title}</strong> · {entry.restored_at ? "Restored" : "Archived"}<p>{entry.reason}</p>
      {state === "paused" && !entry.restored_at && <button type="button" disabled={!connected || busy || steps.length >= 10} onClick={() => void update(entry.step.id, true)}>Review and restore at end</button>}
    </li>)}</ul>}
    {restorable.length > 0 && state === "paused" && <p className="muted">Restoring checks the original dependencies against the current plan.</p>}
    {notice && <p role="status">{notice}</p>}
  </section></>;
}
