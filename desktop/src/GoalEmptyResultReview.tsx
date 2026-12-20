import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Review = { goal_id: string; step_id: string; job_id: string; step_index: number; goal_state: string;
  tree_status: "settled" | "failed"; result_sha256: string; review_sha256: string };
type SavedGoal = { id: string; state: string; current_step: number; steps: { id: string; job_id?: string; state: string }[] };

export default function GoalEmptyResultReview({ goalId, stepId, jobId, index, connected, onSaved }: {
  goalId: string; stepId: string; jobId: string; index: number; connected: boolean; onSaved: (goal: SavedGoal) => void;
}) {
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const args = { id: goalId, stepIndex: index, expectedStepId: stepId, expectedJobId: jobId };
  const digest = (value: unknown) => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
  async function inspect() {
    if (!connected || busy) return;
    setBusy(true); setReview(undefined); setConfirmed(false); setNotice("");
    try {
      const { review: r } = await invoke<{ review: Review }>("backend_goal_action", { ...args, action: "preview_empty_result" });
      if (!r || r.goal_id !== goalId || r.step_id !== stepId || r.job_id !== jobId || r.step_index !== index ||
          !["active", "paused"].includes(r.goal_state) || !["settled", "failed"].includes(r.tree_status) ||
          !digest(r.result_sha256) || !digest(r.review_sha256)) throw new Error();
      setReview(r);
    } catch { setNotice("No settled, empty result could be verified for this milestone."); }
    finally { setBusy(false); }
  }
  async function reject() {
    if (!connected || busy || !review || !confirmed) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ goal: SavedGoal; task_id: null; continued: false }>("backend_goal_action", {
        ...args, action: "reject_empty_result", proposalSha256: review.review_sha256,
      });
      const step = result?.goal?.steps?.[index];
      if (result?.goal?.id !== goalId || result.goal.state !== "paused" || result.goal.current_step !== index ||
          step?.id !== stepId || step.job_id !== jobId || step.state !== "rejected" || result.task_id !== null || result.continued !== false) throw new Error();
      onSaved(result.goal); setReview(undefined); setConfirmed(false); setNotice("Empty result rejected. The goal is paused; revise the milestone before resuming.");
    } catch { setReview(undefined); setConfirmed(false); setNotice("The rejection could not be confirmed. Reload the goal before retrying."); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Review missing milestone output">
    <p className="muted">If the completed task returned no text, inspect its saved state before rejecting it. This starts no work.</p>
    <button type="button" disabled={!connected || busy} onClick={() => void inspect()}>Inspect empty result</button>
    {review && <>
      <p>The saved root result is empty. Specialist tree · {review.tree_status}. Check task history and possible effects before revising.</p>
      <small>Result binding <code>{review.result_sha256}</code></small>
      <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed the empty result and want to pause this milestone.</label>
      <button type="button" disabled={!connected || busy || !confirmed} onClick={() => void reject()}>Reject empty result and pause</button>
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setConfirmed(false); }}>Cancel review</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
