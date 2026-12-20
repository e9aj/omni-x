import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Review = { goal_id: string; step_id: string; enabled: boolean; previously_enabled: boolean;
  route: { provider: string; model: string; endpoint_sha256: string }; maximum_retries: number; review_sha256: string };

export function GoalCheckRetryReview<T extends { id: string }>({ goalId, stepId, editable, onSaved }: {
  goalId: string; stepId: string; editable: boolean; onSaved: (goal: T) => void;
}) {
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current; setReview(undefined); setConfirmed(false); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [goalId, stepId, editable]);

  async function preview(enabled: boolean) {
    if (!editable || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setReview(undefined); setConfirmed(false); setNotice("");
    try {
      const response = await invoke<{ review: Review }>("backend_goal_check_retry", { requestBody: { action: "preview", goal_id: goalId, step_id: stepId, enabled } });
      const value = response?.review;
      if (!value || value.goal_id !== goalId || value.step_id !== stepId || value.enabled !== enabled || value.maximum_retries !== 1 ||
          value.route?.provider !== "omniroute" || typeof value.route.model !== "string" ||
          !/^[a-f0-9]{64}$/.test(value.route.endpoint_sha256) || !/^[a-f0-9]{64}$/.test(value.review_sha256)) throw new Error();
      if (ticket === generation.current) setReview(value);
    } catch { if (ticket === generation.current) setNotice("Retry review unavailable. Use an unstarted non-paid goal without a Workforce and a Strict Free gateway model."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function save() {
    if (!editable || busy || !review || !confirmed) return;
    const ticket = ++generation.current, selected = review;
    setBusy(true); setNotice("");
    try {
      const response = await invoke<{ goal: T; task_id: null; continued: false }>("backend_goal_check_retry", {
        requestBody: { action: "save", goal_id: goalId, step_id: stepId, enabled: selected.enabled,
          review_sha256: selected.review_sha256, confirmed: true },
      });
      if (!response?.goal || response.goal.id !== goalId || response.task_id !== null || response.continued !== false) throw new Error();
      if (ticket === generation.current) {
        onSaved(response.goal); setReview(undefined); setConfirmed(false);
        setNotice("Retry setting saved. No task was started.");
      }
    } catch { if (ticket === generation.current) { setReview(undefined); setConfirmed(false); setNotice("The review changed or could not be saved. Review again."); } }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section className="candidate" aria-label="Corrective retry review">
    <h4>Optional corrective retry</h4>
    <p className="muted">For an unstarted non-paid goal without a Workforce, permit one additional tool-free Strict Free request if this content check fails. The existing shared allowance still applies.</p>
    <button type="button" disabled={!editable || busy} onClick={() => void preview(true)}>Review enabling one retry</button>
    <button type="button" disabled={!editable || busy} onClick={() => void preview(false)}>Review disabling retry</button>
    {review && <div>
      <p>Currently {review.previously_enabled ? "enabled" : "disabled"}. Proposed {review.enabled ? "enabled" : "disabled"} for {review.route.provider}/{review.route.model}.</p>
      <p>Endpoint fingerprint <code>{review.route.endpoint_sha256}</code></p>
      <p>When enabled, both attempts use no tools or delegation and request at most 512 output tokens each. A mismatch checks result content only.</p>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I reviewed this setting and its route.</label>
      <button type="button" disabled={!editable || busy || !confirmed} onClick={() => void save()}>Save reviewed retry setting</button>
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setConfirmed(false); }}>Cancel retry review</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
