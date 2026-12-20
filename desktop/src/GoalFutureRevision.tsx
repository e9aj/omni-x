import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Step = { id: string; title: string; state: string; attempts: number; job_id?: string | null;
  evidence?: string | null; accepted_at?: number | null; prior_job_ids?: string[]; replan_count?: number };
type Review = { goal_id: string; step_index: number; step_id: string; previous_criterion: string;
  revised_criterion: string; owner_note: string; dependencies: string[]; dependent_steps: string[];
  clears_automatic_check: boolean; review_sha256: string };

export function GoalFutureRevision<T extends { id: string }>({ goalId, cursor, steps, connected, onSaved }: {
  goalId: string; cursor: number; steps: Step[]; connected: boolean; onSaved: (goal: T) => void;
}) {
  const [target, setTarget] = useState("");
  const [criterion, setCriterion] = useState("");
  const [note, setNote] = useState("");
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const candidates = steps.map((step, index) => ({ step, index })).filter(({ step, index }) =>
    index > cursor && step.state === "pending" && !step.job_id && step.attempts === 0 && !step.evidence &&
    step.accepted_at == null && !step.prior_job_ids?.length && (step.replan_count ?? 0) < 3);
  const selected = candidates.find(({ step }) => step.id === target);
  function invalidate() { setReview(undefined); setConfirmed(false); setNotice(""); }
  if (!candidates.length) return null;

  async function inspect() {
    if (!connected || busy || !selected || !criterion.trim() || note.trim().length < 20) return;
    setBusy(true); invalidate();
    try {
      const result = await invoke<{ review: Review }>("backend_goal_action", { id: goalId, action: "preview_future_revision",
        stepIndex: selected.index, expectedStepId: target, revisedCriterion: criterion.trim(), ownerNote: note.trim() });
      const r = result?.review;
      if (!r || r.goal_id !== goalId || r.step_index !== selected.index || r.step_id !== target ||
          r.revised_criterion !== criterion.trim() || r.owner_note !== note.trim() ||
          typeof r.previous_criterion !== "string" || !Array.isArray(r.dependencies) || !Array.isArray(r.dependent_steps) ||
          typeof r.clears_automatic_check !== "boolean" || !/^[a-f0-9]{64}$/.test(r.review_sha256)) throw new Error();
      setReview(r);
    } catch { setNotice("The plan or revision could not be reviewed. Reload the goal and check the criterion and reason."); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!connected || busy || !confirmed || !review || !selected || review.step_id !== target ||
        review.step_index !== selected.index || review.revised_criterion !== criterion.trim() || review.owner_note !== note.trim()) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ goal: T & { state: string; current_step: number }; task_id: null; continued: false }>("backend_goal_action", {
        id: goalId, action: "save_future_revision", stepIndex: review.step_index, expectedStepId: target,
        revisedCriterion: review.revised_criterion, ownerNote: review.owner_note, proposalSha256: review.review_sha256,
      });
      if (result?.goal?.id !== goalId || result.goal.state !== "paused" || result.goal.current_step !== cursor ||
          result.task_id !== null || result.continued !== false) throw new Error();
      onSaved(result.goal); setTarget(""); setCriterion(""); setNote(""); invalidate();
      setNotice("Future milestone revised. The goal remains paused and no task was started.");
    } catch { setReview(undefined); setConfirmed(false); setNotice("The plan changed or the revision could not be saved. Preview it again."); }
    finally { setBusy(false); }
  }
  const names = (ids: string[]) => ids.map((id) => steps.find((step) => step.id === id)?.title ?? id).join(", ") || "None";
  return <section className="candidate" aria-label="Review future milestone revision">
    <h4>Revise future work while paused</h4>
    <p className="muted">Review the exact plan change before saving. Dependencies and budgets are retained. Resume separately.</p>
    <label>Future milestone<select value={target} disabled={busy} onChange={(event) => { setTarget(event.target.value); invalidate(); }}>
      <option value="">Choose a milestone</option>{candidates.map(({ step }) => <option key={step.id} value={step.id}>{step.title}</option>)}
    </select></label>
    <label>Revised criterion<textarea maxLength={500} value={criterion} disabled={busy} onChange={(event) => { setCriterion(event.target.value); invalidate(); }} /></label>
    <label>Reason for revision<textarea maxLength={500} value={note} disabled={busy} onChange={(event) => { setNote(event.target.value); invalidate(); }} /></label>
    <button type="button" disabled={!connected || busy || !selected || !criterion.trim() || note.trim().length < 20} onClick={() => void inspect()}>Preview revision</button>
    {review && <>
      <p>Current criterion · {review.previous_criterion}</p><p>Revised criterion · {review.revised_criterion}</p>
      <p>Prerequisites · {names(review.dependencies)}</p><p>Dependent milestones · {names(review.dependent_steps)}</p>
      {review.clears_automatic_check && <p role="note">The existing automatic result check will be removed. Review a new check separately.</p>}
      <small>Plan review {review.review_sha256}</small>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={(event) => setConfirmed(event.target.checked)} /> I reviewed this exact revision and its dependencies.</label>
      <button type="button" disabled={!connected || busy || !confirmed} onClick={() => void save()}>Save revision without resuming</button>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
