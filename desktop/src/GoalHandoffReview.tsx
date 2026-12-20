import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { goalHandoffRows, verifiedGoalHandoffText, type GoalHandoff } from "./goal-handoff-review";

export function GoalHandoffReview({ goalId, index, steps, state, connected }: {
  goalId: string; index: number; steps: Array<{ id: string; title: string }>; state: string; connected: boolean;
}) {
  const [review, setReview] = useState<GoalHandoff>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [text, setText] = useState<string>();
  const generation = useRef(0);
  const live = useRef({ goalId, index, state, connected, stepId: steps[index]?.id });
  live.current = { goalId, index, state, connected, stepId: steps[index]?.id };
  useEffect(() => {
    ++generation.current; setReview(undefined); setText(undefined); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [goalId, index, state, connected, steps[index]?.id]);
  const isCurrent = (ticket: number) => ticket === generation.current && live.current.connected &&
    live.current.goalId === goalId && live.current.index === index && live.current.state === state &&
    live.current.stepId === steps[index]?.id;
  async function inspect() {
    if (busy || !connected) return;
    const ticket = ++generation.current;
    setBusy(true); setReview(undefined); setText(undefined); setNotice("");
    try {
      const response = await invoke<{ preview: { goal_id: string; goal_state: string; step_index: number;
        step_id: string; step_state: string; handoff: GoalHandoff | null } }>("backend_goal_execution_preview", { id: goalId });
      const p = response.preview;
      if (p.goal_id !== goalId || p.goal_state !== state || p.step_index !== index || p.step_id !== steps[index]?.id ||
          p.step_state !== "pending" || !p.handoff) throw new Error();
      goalHandoffRows(p.handoff, goalId, index, steps);
      if (isCurrent(ticket)) setReview(p.handoff);
    } catch { if (isCurrent(ticket)) setNotice("The saved milestone or evidence changed. Refresh the goal and review again."); }
    finally { if (isCurrent(ticket)) setBusy(false); }
  }
  async function reveal() {
    if (busy || !connected || !review || review.status !== "ready" || !review.handoff_sha256 || !review.handoff_chars) return;
    const ticket = ++generation.current;
    setBusy(true); setText(undefined); setNotice("");
    try {
      const result = await invoke<{ handoff: unknown }>("backend_goal_execution_preview", {
        id: goalId, handoffSha256: review.handoff_sha256,
      });
      const checked = await verifiedGoalHandoffText(result.handoff, review);
      if (isCurrent(ticket)) setText(checked);
    } catch { if (isCurrent(ticket)) { setReview(undefined); setNotice("The handoff changed or could not be verified. Inspect it again."); } }
    finally { if (isCurrent(ticket)) setBusy(false); }
  }
  const rows = review ? goalHandoffRows(review, goalId, index, steps) : [];
  return <section className="candidate" aria-label="Next milestone evidence handoff">
    <button type="button" disabled={!connected || busy} onClick={() => void inspect()}>Inspect next milestone evidence handoff</button>
    {review?.status === "unavailable" && <p role="alert">The bounded handoff could not be verified. Review prior evidence and the pinned Workforce before resuming.</p>}
    {review?.status === "ready" && <>
      <p>Milestone {index + 1} · {review.handoff_chars} characters of bounded evidence context when checked.</p>
      {rows.length ? <ul>{rows.map(row => <li key={row.step_id}>
        <strong>{row.milestone}. {row.title}</strong> · {row.relation} · {row.excerpt_chars} result characters and {row.observation_chars} observation characters
        {(row.excerpt_truncated || row.observation_truncated) && <span> · shortened for handoff</span>}
      </li>)}</ul> : <p>No earlier milestone evidence is included.</p>}
      <p>Handoff fingerprint <code>{review.handoff_sha256}</code></p>
      {!!review.handoff_chars && (text === undefined ?
        <button type="button" disabled={!connected || busy} onClick={() => void reveal()}>Show exact local handoff text</button> : <>
          <p className="muted">This text may contain private details. It is shown locally only and is untrusted reference material.</p>
          <label>Exact evidence handoff<textarea className="document-preview" readOnly value={text} /></label>
          <button type="button" onClick={() => setText(undefined)}>Hide handoff text</button>
        </>)}
      <p className="muted">Dispatch checks the current evidence again. This inspection starts no work and grants no permissions.</p>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
