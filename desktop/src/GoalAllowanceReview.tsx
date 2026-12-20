import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type GoalAllowance = { id: string; state: string; paid_authorized: boolean;
  request_budget?: { limit_count: number; used: number } | null; token_budget?: { limit_count: number; reserved: number; reported: number; unreported: number } | null };
type Review = { goal_id: string; step_index: number; step_id: string;
  settled_tasks: { total: number; completed: number; failed: number; cancelled: number };
  current: { request: { limit_count: number; used: number }; token: { limit_count: number; reserved: number; reported: number; unreported: number } };
  proposed: { request_limit: number; token_limit: number }; reason: string; review_sha256: string };

export default function GoalAllowanceReview({ goal, disabled, onSaved }: {
  goal: GoalAllowance; disabled: boolean; onSaved: (goal: unknown) => void;
}) {
  const [requests, setRequests] = useState(goal.request_budget?.limit_count ?? 0);
  const [tokens, setTokens] = useState(goal.token_budget?.limit_count ?? 0);
  const [reason, setReason] = useState("");
  const [review, setReview] = useState<Review | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  if (goal.state !== "paused" || goal.paid_authorized || !goal.request_budget || !goal.token_budget) return null;
  const valid = Number.isInteger(requests) && requests >= 1 && requests <= 100 && Number.isInteger(tokens) &&
    tokens >= 100 && tokens <= 10_000_000 && reason.trim().length >= 20;
  const reset = () => { setReview(null); setConfirmed(false); setMessage(""); };
  async function preview() {
    if (disabled || busy || !valid) return;
    setBusy(true); reset();
    try {
      const result = await invoke<Review>("backend_goal_allowance_review", { requestBody: {
        action: "preview", goal_id: goal.id, request_limit: requests, token_limit: tokens, reason,
      } });
      if (result.goal_id !== goal.id || result.proposed.request_limit !== requests || result.proposed.token_limit !== tokens ||
          !/^[a-f0-9]{64}$/.test(result.review_sha256)) throw new Error("Invalid allowance preview.");
      setReview(result); setMessage("Review the exact limits and charged usage. No task was started.");
    } catch (error) { setMessage(String(error)); }
    finally { setBusy(false); }
  }
  async function save() {
    if (disabled || busy || !review || !confirmed || review.goal_id !== goal.id ||
        review.proposed.request_limit !== requests || review.proposed.token_limit !== tokens || review.reason !== reason.trim()) return;
    setBusy(true); setMessage("");
    try {
      const result = await invoke<{ goal: GoalAllowance }>("backend_goal_allowance_review", { requestBody: {
        action: "save", goal_id: goal.id, request_limit: requests, token_limit: tokens, reason,
        review_sha256: review.review_sha256, confirmed: true,
      } });
      if (result.goal.id !== goal.id || result.goal.state !== "paused" || result.goal.paid_authorized ||
          result.goal.request_budget?.limit_count !== requests || result.goal.token_budget?.limit_count !== tokens) throw new Error("Invalid allowance confirmation.");
      onSaved(result.goal); reset(); setReason(""); setMessage("Allowance saved. Goal remains paused; Resume separately after reviewing the checkpoint.");
    } catch (error) { reset(); setMessage(`Save was not confirmed. Refresh the saved goal before another review. ${String(error)}`); }
    finally { setBusy(false); }
  }
  return <details className="candidate">
    <summary>Review an unpaid allowance increase</summary>
    <p className="muted">Increase the existing admission limits within the original maximums. Usage and accepted evidence remain charged and unchanged. Paid authorisation and tool permissions cannot change here. Resume is separate.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Proposed limits</legend>
      <label>Provider attempt limit<input type="number" min={1} max={100} value={requests} onChange={(event) => { setRequests(Number(event.target.value)); reset(); }} /></label>
      <label>Token allowance<input type="number" min={100} max={10_000_000} value={tokens} onChange={(event) => { setTokens(Number(event.target.value)); reset(); }} /></label>
      <label>Reason for increase<textarea maxLength={500} value={reason} onChange={(event) => { setReason(event.target.value); reset(); }} placeholder="Explain why the remaining work needs a larger allowance" /></label>
      <button type="button" disabled={!valid} onClick={() => void preview()}>Preview allowance change</button>
      {review && <section className="candidate" aria-label="Exact allowance review">
        <p>Settled task evidence · {review.settled_tasks.total} tasks: {review.settled_tasks.completed} completed, {review.settled_tasks.failed} failed, {review.settled_tasks.cancelled} cancelled. Changes require a fresh preview.</p>
        <p>Milestone {review.step_index + 1} · requests {review.current.request.used} used, limit {review.current.request.limit_count} → {review.proposed.request_limit}</p>
        <p>Tokens {review.current.token.reserved} charged, limit {review.current.token.limit_count} → {review.proposed.token_limit}. Reported {review.current.token.reported}; unavailable usage results {review.current.token.unreported}.</p>
        <p>Reason: {review.reason}</p>
        <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I reviewed these limits and usage. Keep the goal paused.</label>
        <button type="button" disabled={!confirmed} onClick={() => void save()}>Save reviewed allowance without resuming</button>
        <button type="button" onClick={reset}>Discard allowance preview</button>
      </section>}
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}
