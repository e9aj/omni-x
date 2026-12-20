import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Review = { goal_id: string; step_id: string; job_id: string; step_index: number; goal_state: string;
  criterion: string; check: { pointer: string; expected_json: string; criterion_id: string; kind?: string };
  result_sha256: string; status: "different" | "path_missing" | "not_valid_json"; review_sha256: string };
type Saved = { id: string; state: string; current_step: number; steps: { id: string; state: string; job_id?: string | null }[] };

export function GoalFailedCheckReview<T extends { id: string }>({ goalId, index, stepId, jobId, connected, onSaved }: {
  goalId: string; index: number; stepId: string; jobId: string; connected: boolean; onSaved: (goal: T) => void;
}) {
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
  const explanation = { different: "The saved result differs from the configured check.",
    path_missing: "The configured JSON pointer was absent.", not_valid_json: "The saved result was not unambiguous valid JSON." };
  async function inspect() {
    if (!connected || busy) return;
    setBusy(true); setReview(undefined); setConfirmed(false); setNotice("");
    try {
      const result = await invoke<{ review: Review }>("backend_goal_failed_check_review", { id: goalId, stepId, jobId });
      const r = result?.review;
      if (!r || r.goal_id !== goalId || r.step_id !== stepId || r.job_id !== jobId || r.step_index !== index ||
          !["active", "paused"].includes(r.goal_state) || !Object.hasOwn(explanation, r.status) ||
          !hash(r.result_sha256) || !hash(r.review_sha256) || typeof r.criterion !== "string" ||
          !r.check || typeof r.check.pointer !== "string" || typeof r.check.expected_json !== "string") throw new Error();
      setReview(r);
    } catch { setNotice("No current failed automatic check could be verified. Review the saved result and goal state."); }
    finally { setBusy(false); }
  }
  async function reject() {
    if (!connected || busy || !review || !confirmed) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ goal: T & Saved; task_id: null; continued: false }>("backend_goal_failed_check_review", {
        id: goalId, stepId, jobId, reviewSha256: review.review_sha256, confirmed: true,
      });
      const step = result?.goal?.steps?.[index];
      if (result?.goal?.id !== goalId || result.goal.state !== "paused" || result.goal.current_step !== index ||
          step?.id !== stepId || step.job_id !== jobId || step.state !== "rejected" ||
          result.task_id !== null || result.continued !== false) throw new Error();
      onSaved(result.goal); setReview(undefined); setConfirmed(false);
      setNotice("Milestone rejected and goal paused. Review a revised criterion before resuming.");
    } catch {
      setReview(undefined); setConfirmed(false);
      setNotice("The rejection could not be confirmed. Reload the goal before trying again.");
    } finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Review automatic check failure">
    <button type="button" disabled={!connected || busy} onClick={() => void inspect()}>Inspect automatic check outcome</button>
    {review && <>
      <h5>Configured check did not match</h5>
      <p>{explanation[review.status]} Result SHA-256 <code>{review.result_sha256}</code></p>
      {review.goal_state === "paused" && <p>The goal is paused. After reviewing and rejecting this result, you can draft a corrective criterion from the configured check.</p>}
      <p>Criterion · {review.criterion}</p>
      {review.check.kind === "literal_text_v1" ? <p>Expected case-sensitive literal <code>{review.check.expected_json}</code></p> :
        <p>Pointer <code>{review.check.pointer || "(root)"}</code> · expected <code>{review.check.expected_json}</code></p>}
      <p className="muted">This check covers saved result content only. Review the full result before rejecting. Rejection pauses the goal and starts no work. A revised criterion requires a separate verification setting.</p>
      <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
        I reviewed this exact result and want to reject the milestone.</label>
      <button type="button" disabled={!connected || busy || !confirmed} onClick={() => void reject()}>Reject and pause</button>
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setConfirmed(false); }}>Cancel review</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
