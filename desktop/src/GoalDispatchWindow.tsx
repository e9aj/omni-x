import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import GoalWindowRenewal from "./GoalWindowRenewal";

type Window = { seconds: number; started_at: number | null };
type Goal = { id: string; state: string; updated: number; paid_authorized: boolean; steps: Array<{ id: string; dispatch_window?: Window }> };
type Review = { goal_id: string; current_seconds: number | null; seconds: number | null; review_sha256: string };

export default function GoalDispatchWindow({ goal, disabled, onSaved }: {
  goal: Goal; disabled: boolean; onSaved: (goal: unknown) => void;
}) {
  const saved = goal.steps[0]?.dispatch_window;
  const [enabled, setEnabled] = useState(Boolean(saved));
  const [seconds, setSeconds] = useState(saved?.seconds ?? 3600);
  const [review, setReview] = useState<(Review & { updated: number }) | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const reset = () => { setReview(null); setConfirmed(false); setNotice(""); };
  const valid = !enabled || (Number.isInteger(seconds) && seconds >= 60 && seconds <= 86400);
  const proposed = enabled ? seconds : null;
  const exact = review && review.updated === goal.updated && review.seconds === proposed;
  async function preview() {
    if (disabled || busy || !valid || goal.state !== "draft") return;
    setBusy(true); reset();
    try {
      const result = await invoke<Review>("backend_goal_dispatch_window", {
        requestBody: { action: "preview", goal_id: goal.id, seconds: proposed },
      });
      if (result.goal_id !== goal.id || result.seconds !== proposed ||
          !/^[a-f0-9]{64}$/.test(result.review_sha256)) throw new Error("Invalid dispatch window preview.");
      setReview({ ...result, updated: goal.updated });
      setNotice("Review the admission limit before saving. No work has started.");
    } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }
  async function save() {
    if (disabled || busy || !exact || !confirmed || !review || goal.state !== "draft") return;
    setBusy(true);
    try {
      const result = await invoke<{ goal: Goal }>("backend_goal_dispatch_window", { requestBody: {
        action: "save", goal_id: goal.id, seconds: proposed, review_sha256: review.review_sha256, confirmed: true,
      } });
      if (result.goal.id !== goal.id || result.goal.state !== "draft" ||
          (result.goal.steps[0]?.dispatch_window?.seconds ?? null) !== proposed) throw new Error("Save was not confirmed.");
      onSaved(result.goal); reset(); setNotice("Dispatch window saved. Start remains a separate action.");
    } catch (error) { reset(); setNotice(`Save was not confirmed. Refresh the goal before retrying. ${String(error)}`); }
    finally { setBusy(false); }
  }
  if (goal.state !== "draft" && !saved) return null;
  const deadline = saved?.started_at == null ? null : saved.started_at + saved.seconds;
  return <details className="candidate">
    <summary>Goal dispatch window {saved ? `· ${saved.seconds} seconds` : "· optional"}</summary>
    <p className="muted">Limits new milestone and specialist job claims from the first Start. Time continues during pauses and restarts. Already-running work is not interrupted. An expired paused unpaid goal can receive a separately reviewed renewal.</p>
    {deadline !== null && <p role="status">Dispatch deadline: {new Date(deadline * 1000).toLocaleString()}.</p>}
    {goal.state === "draft" && <fieldset disabled={disabled || busy}>
      <legend>Review before starting</legend>
      <label><input type="checkbox" checked={enabled} onChange={(event) => { setEnabled(event.target.checked); reset(); }} /> Limit the dispatch window</label>
      {enabled && <label>Window in seconds<input type="number" min={60} max={86400} value={seconds}
        onChange={(event) => { setSeconds(Number(event.target.value)); reset(); }} /></label>}
      <button type="button" disabled={!valid} onClick={() => void preview()}>Preview dispatch window</button>
      {exact && review && <section aria-label="Exact dispatch window review">
        <p>Current: {review.current_seconds === null ? "no limit" : `${review.current_seconds} seconds`} · proposed: {proposed === null ? "no limit" : `${proposed} seconds`}.</p>
        <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I reviewed this limit.</label>
        <button type="button" disabled={!confirmed} onClick={() => void save()}>Save reviewed dispatch window</button>
      </section>}
    </fieldset>}
    {notice && <p role="status">{notice}</p>}
    {goal.state === "paused" && <GoalWindowRenewal key={`${goal.id}:${goal.updated}`} goal={goal} disabled={disabled} onSaved={onSaved} />}
  </details>;
}
