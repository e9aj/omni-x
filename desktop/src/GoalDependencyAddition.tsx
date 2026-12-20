import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { GoalDependencyRemovalReview } from "./GoalDependencyRemovalReview";

type Step = { id: string; title: string; state: string; job_id?: string | null; attempts: number;
  depends_on?: string[]; evidence?: string | null; accepted_at?: number | null; prior_job_ids?: string[];
  recovery_review?: object; replan_count?: number };
type Goal = { id: string; state: string; current_step: number; steps: Step[] };
type Review = { goal_id: string; source_step_id: string; target_step_id: string; reason: string;
  dependencies: string[]; review_sha256: string };

export function GoalDependencyAddition<T extends { id: string }>({ goalId, state, cursor, steps, connected, onSaved }: {
  goalId: string; state: string; cursor: number; steps: Step[]; connected: boolean; onSaved: (goal: T) => void;
}) {
  const [source, setSource] = useState("");
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const targets = steps.filter((step, index) => index > cursor && step.state === "pending" &&
    step.job_id == null && step.attempts === 0 && !step.evidence && step.accepted_at == null &&
    !step.prior_job_ids?.length && !step.recovery_review && !step.replan_count);
  const targetIndex = steps.findIndex((step) => step.id === target);
  const sources = steps.filter((step, index) => index < targetIndex && step.state !== "rejected" &&
    !steps[targetIndex]?.depends_on?.includes(step.id));
  if (!["draft", "paused"].includes(state) || !targets.length) return null;
  function invalidate() { setReview(undefined); setConfirmed(false); setNotice(""); }
  async function inspect() {
    if (!connected || busy || !targets.some((s) => s.id === target) || !sources.some((s) => s.id === source) ||
        reason.trim().length < 20) return;
    setBusy(true); invalidate();
    try {
      const result = await invoke<{ review: Review }>("backend_goal_add_dependency", {
        id: goalId, sourceStepId: source, targetStepId: target, reason: reason.trim(),
      });
      const r = result?.review;
      if (!r || r.goal_id !== goalId || r.source_step_id !== source || r.target_step_id !== target ||
          r.reason !== reason.trim() || !Array.isArray(r.dependencies) || !r.dependencies.includes(source) ||
          !/^[a-f0-9]{64}$/.test(r.review_sha256)) throw new Error();
      setReview(r);
    } catch { setNotice("The saved plan changed or cannot be reviewed. Refresh the goal before linking work."); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!connected || busy || !confirmed || !review || review.source_step_id !== source ||
        review.target_step_id !== target || review.reason !== reason.trim()) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ goal: T & Goal; task_id: null; continued: false }>("backend_goal_add_dependency", {
        id: goalId, sourceStepId: source, targetStepId: target, reason: reason.trim(),
        reviewSha256: review.review_sha256, confirmed: true,
      });
      if (result?.goal?.id !== goalId || result.goal.state !== state || result.goal.current_step !== cursor ||
          result.task_id !== null || result.continued !== false ||
          !result.goal.steps.find((s) => s.id === target)?.depends_on?.includes(source)) throw new Error();
      onSaved(result.goal); setSource(""); setTarget(""); setReason(""); invalidate();
      setNotice("Dependency saved. No task was started.");
    } catch { setReview(undefined); setConfirmed(false); setNotice("The plan changed or the dependency could not be saved. Reload and review again."); }
    finally { setBusy(false); }
  }

  async function remove(targetStep: Step, dependency: string) {
    if (!connected || busy || state !== "draft" || !targetStep.depends_on?.includes(dependency) ||
        !window.confirm("Remove this reviewed draft dependency? All milestones remain saved and no work will start.")) return;
    setBusy(true); invalidate();
    try {
      const result = await invoke<{ goal: T & Goal; task_id: null; continued: false }>("backend_goal_remove_dependency", {
        id: goalId, expectedCurrentStep: cursor, expectedStepIds: steps.map((step) => step.id),
        beforeStepId: targetStep.id, expectedDependencies: targetStep.depends_on, dependencyId: dependency,
      });
      if (result?.goal?.id !== goalId || result.goal.state !== "draft" || result.goal.current_step !== cursor ||
          result.task_id !== null || result.continued !== false || result.goal.steps.length !== steps.length ||
          !steps.every((step, index) => result.goal.steps[index].id === step.id &&
            JSON.stringify(result.goal.steps[index].depends_on ?? []) === JSON.stringify(
              (step.depends_on ?? []).filter((id) => step.id !== targetStep.id || id !== dependency)))) throw new Error();
      onSaved(result.goal); setNotice("Draft dependency removed. No task was started.");
    } catch { setNotice("Removal was not confirmed. Reload the goal before trying again."); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Link existing goal milestones">
    <h4>Link existing milestones</h4>
    <p className="muted">Add a prerequisite to untouched future work. Earlier evidence will be included in the dependent milestone’s handoff.</p>
    {state === "paused" && <GoalDependencyRemovalReview goalId={goalId} state={state} cursor={cursor} steps={steps}
      connected={connected} onSaved={onSaved} />}
    {state === "draft" && <p className="muted">Review links before starting. Remove all links before replacing the draft plan.</p>}
    {state === "draft" && steps.filter((step) => step.depends_on?.length).map((step) => <div key={step.id}>
      {(step.depends_on ?? []).map((id) => <p key={id}>
        {steps.find((sourceStep) => sourceStep.id === id)?.title ?? "Unavailable prerequisite"} → {step.title}{" "}
        <button type="button" disabled={!connected || busy} onClick={() => void remove(step, id)}>Remove draft link</button>
      </p>)}
    </div>)}
    <label>Future milestone<select value={target} disabled={busy} onChange={(event) => {
      setTarget(event.target.value); setSource(""); invalidate();
    }}><option value="">Choose a future milestone</option>{targets.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}</select></label>
    <label>Prerequisite<select value={source} disabled={busy || !target} onChange={(event) => { setSource(event.target.value); invalidate(); }}>
      <option value="">Choose an earlier milestone</option>{sources.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}</select></label>
    <label>Reason for the dependency<textarea value={reason} maxLength={500} disabled={busy}
      onChange={(event) => { setReason(event.target.value); invalidate(); }} /></label>
    <button type="button" disabled={!connected || busy || !source || !target || reason.trim().length < 20}
      onClick={() => void inspect()}>Preview dependency</button>
    {review && <>
      <p>Link <strong>{steps.find((s) => s.id === source)?.title}</strong> as a prerequisite of <strong>{steps.find((s) => s.id === target)?.title}</strong>.</p>
      <p>Reason · {review.reason}</p><small>Plan review {review.review_sha256}</small>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={(event) => setConfirmed(event.target.checked)} />
        I reviewed this exact dependency and its evidence handoff.</label>
      <button type="button" disabled={!connected || busy || !confirmed} onClick={() => void save()}>Save dependency without starting work</button>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
