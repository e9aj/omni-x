import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseGoalResumeReview, type GoalResumeReviewData } from "./goal-resume-review";

export function GoalResumeReview({ goalId, cursor, stepId, stepTitle, connected, onResumed }: {
  goalId: string; cursor: number; stepId: string; stepTitle: string; connected: boolean; onResumed: () => void;
}) {
  const [review, setReview] = useState<GoalResumeReviewData>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  async function preview() {
    if (!connected || busy) return;
    setBusy(true); setReview(undefined); setConfirmed(false); setNotice("");
    try {
      const result = await invoke<{ review: unknown }>("backend_goal_action", { id: goalId, action: "preview_resume" });
      setReview(parseGoalResumeReview(result?.review, goalId, cursor, stepId));
    } catch { setNotice("The saved goal or its current policy could not be reviewed. Refresh the goal before resuming."); }
    finally { setBusy(false); }
  }

  async function resume() {
    if (!connected || busy || !confirmed || !review || review.goal_id !== goalId ||
        review.step_index !== cursor || review.step_id !== stepId) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ goal: { id: string }; task_id: string | null; continued: boolean }>("backend_goal_action", {
        id: goalId, action: "reviewed_resume", proposalSha256: review.review_sha256,
      });
      if (result?.goal?.id !== goalId || !result.task_id || result.continued !== true) throw new Error();
      setReview(undefined); setConfirmed(false); setNotice("Goal resumed under the current policy."); onResumed();
    } catch { setReview(undefined); setConfirmed(false); setNotice("Resume was not confirmed. Refresh the goal and review the current checkpoint before retrying."); }
    finally { setBusy(false); }
  }

  return <section className="candidate" aria-label="Review paused goal resume">
    <h4>Review before resuming</h4>
    <p className="muted">Review the saved cursor, allowance and current policy. Execution checks still apply when the task is dispatched.</p>
    <button type="button" disabled={!connected || busy} onClick={() => void preview()}>Preview resume</button>
    {review && <>
      <p>Milestone {review.step_index + 1} · {stepTitle}</p>
      <p>Requests {review.requests_used}/{review.request_limit} · tokens reserved {review.tokens_reserved}/{review.token_limit}</p>
      <p>Mode {review.runtime_mode} · provider {review.provider} · model {review.model} · tools {review.tool_policy} · paid use {review.paid_use_enabled ? "enabled" : "disabled"}</p>
      <p>Reported tokens {review.tokens_reported} · unreported usage {review.tokens_unreported}</p>
      {review.dispatch_expires_at !== null && <p>Dispatch window ends {new Date(review.dispatch_expires_at * 1000).toLocaleString()}.</p>}
      <small>Handoff digest {review.handoff_sha256}</small>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={event => setConfirmed(event.target.checked)} /> I approve resuming this exact checkpoint with these limits and policy.</label>
      <button type="button" disabled={!connected || busy || !confirmed} onClick={() => void resume()}>Resume reviewed goal</button>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
