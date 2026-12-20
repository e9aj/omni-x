import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Window = { seconds: number; started_at: number | null };
type Goal = { id: string; state: string; paid_authorized: boolean; steps: Array<{
  dispatch_window?: Window; dispatch_window_history?: Array<Window & { renewed_at: number }>;
}> };
type Review = { goal_id: string; step_index: number; current: Window; seconds: number; reason: string;
  renewals: number; request_budget: { used: number; limit_count: number };
  token_budget: { reserved: number; limit_count: number }; review_sha256: string };

export default function GoalWindowRenewal({ goal, disabled, onSaved }: {
  goal: Goal; disabled: boolean; onSaved: (goal: unknown) => void;
}) {
  const window = goal.steps[0]?.dispatch_window;
  const deadline = window?.started_at == null ? null : (window.started_at + window.seconds) * 1000;
  const [now, setNow] = useState(Date.now);
  const [seconds, setSeconds] = useState(window?.seconds ?? 3600);
  const [reason, setReason] = useState("");
  const [review, setReview] = useState<Review | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    if (deadline === null || deadline <= Date.now()) return;
    const timer = globalThis.setTimeout(() => setNow(Date.now()), Math.min(deadline - Date.now() + 1, 86400000));
    return () => globalThis.clearTimeout(timer);
  }, [deadline]);
  if (goal.state !== "paused" || goal.paid_authorized || deadline === null || now < deadline) return null;
  const valid = Number.isInteger(seconds) && seconds >= 60 && seconds <= 86400 && reason.trim().length >= 20;
  const reset = () => { setReview(null); setConfirmed(false); setNotice(""); };
  async function preview() {
    if (disabled || busy || !valid) return;
    setBusy(true); reset();
    try {
      const result = await invoke<Review>("backend_goal_window_renewal", { requestBody: {
        action: "preview", goal_id: goal.id, seconds, reason,
      } });
      if (result.goal_id !== goal.id || result.seconds !== seconds || result.reason !== reason.trim() ||
          !/^[a-f0-9]{64}$/.test(result.review_sha256)) throw new Error("Invalid renewal preview.");
      setReview(result); setNotice("Review the new window and unchanged usage. No work has started.");
    } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }
  async function save() {
    if (disabled || busy || !review || !confirmed || review.seconds !== seconds || review.reason !== reason.trim()) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ goal: Goal }>("backend_goal_window_renewal", { requestBody: {
        action: "save", goal_id: goal.id, seconds, reason, confirmed: true, review_sha256: review.review_sha256,
      } });
      if (result.goal.id !== goal.id || result.goal.state !== "paused" || result.goal.paid_authorized ||
          result.goal.steps[0]?.dispatch_window?.seconds !== seconds || !result.goal.steps[0]?.dispatch_window?.started_at)
        throw new Error("Renewal was not confirmed.");
      onSaved(result.goal); reset(); setReason(""); setNotice("Window renewed. Resume remains a separate action.");
    } catch (error) { reset(); setNotice(`Refresh the goal before retrying. ${String(error)}`); }
    finally { setBusy(false); }
  }
  return <details className="candidate">
    <summary>Review expired dispatch window</summary>
    <p className="muted">Renewal starts a new wall-clock window immediately, including time spent paused. It does not start work, reset usage or change permissions. Resume separately.</p>
    {!!goal.steps[0]?.dispatch_window_history?.length && <p>Previous windows: {goal.steps[0].dispatch_window_history.map(item =>
      `${item.seconds}s from ${new Date((item.started_at ?? 0) * 1000).toLocaleString()}`).join(" · ")}</p>}
    <fieldset disabled={disabled || busy}>
      <legend>Proposed renewal</legend>
      <label>Window in seconds<input type="number" min={60} max={86400} value={seconds} onChange={event => { setSeconds(Number(event.target.value)); reset(); }} /></label>
      <label>Reason<textarea maxLength={500} value={reason} onChange={event => { setReason(event.target.value); reset(); }} /></label>
      <button type="button" disabled={!valid} onClick={() => void preview()}>Preview renewal</button>
      {review && <section aria-label="Exact dispatch renewal review">
        <p>Milestone {review.step_index + 1} · {review.current.seconds}s → {review.seconds}s · previous renewals {review.renewals}</p>
        <p>Requests {review.request_budget.used}/{review.request_budget.limit_count} · tokens charged {review.token_budget.reserved}/{review.token_budget.limit_count}</p>
        <p>Reason: {review.reason}</p>
        <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed this renewal and understand the clock starts on save.</label>
        <button type="button" disabled={!confirmed} onClick={() => void save()}>Save renewal without resuming</button>
        <button type="button" onClick={reset}>Discard preview</button>
      </section>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
