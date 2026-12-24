import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Review = { goal_id: string; objective: string; remaining: Array<{ step_id: string; criterion: string; depends_on: string[];
  source_prerequisites: Array<{ step_id: string; milestone: number; criterion: string; result_sha256: string }> }>;
  request_limit: number; token_limit: number; owner_note: string; source_tree_sha256: string; review_sha256: string; paid_authorized: false };
type Draft = { id: string; state: string; paid_authorized: boolean; workforce_id?: string | null;
  workforce_revision?: string | null; acceptance_criteria: Array<{ text: string }>;
  request_budget: { limit_count: number; used: number }; token_budget: { limit_count: number; reserved: number } };
const hash = (value: unknown) => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);

export function GoalSuccessorDraft({ goalId, connected, onCreated }: {
  goalId: string; connected: boolean; onCreated: (draft: Draft) => void;
}) {
  const [requests, setRequests] = useState(20);
  const [tokens, setTokens] = useState(100000);
  const [note, setNote] = useState("");
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const valid = Number.isInteger(requests) && requests >= 1 && requests <= 100 && Number.isInteger(tokens) &&
    tokens >= 100 && tokens <= 10000000 && note.trim().length >= 20;
  function reset() { setReview(undefined); setConfirmed(false); setNotice(""); }
  async function preview() {
    if (!connected || busy || !valid) return;
    setBusy(true); reset();
    try {
      const result = await invoke<{ review: Review }>("backend_goal_action", { id: goalId, action: "preview_successor",
        requestLimit: requests, tokenLimit: tokens, ownerNote: note.trim() });
      const r = result.review;
      if (r.goal_id !== goalId || r.request_limit !== requests || r.token_limit !== tokens || r.owner_note !== note.trim() ||
          r.paid_authorized !== false || !hash(r.review_sha256) || !hash(r.source_tree_sha256) ||
          typeof r.objective !== "string" || !Array.isArray(r.remaining) || !r.remaining.length || r.remaining.length > 10 ||
          !r.remaining.every(s => typeof s.step_id === "string" && typeof s.criterion === "string" && Array.isArray(s.depends_on) &&
            Array.isArray(s.source_prerequisites) && s.source_prerequisites.every(p => typeof p.step_id === "string" &&
              s.depends_on.includes(p.step_id) && Number.isInteger(p.milestone) && p.milestone > 0 &&
              typeof p.criterion === "string" && hash(p.result_sha256)))) throw new Error();
      setReview(r);
    } catch { setNotice("A successor is available only for a settled, stopped goal with no direct retry allowance. Refresh and review the source."); }
    finally { setBusy(false); }
  }
  async function create() {
    if (!connected || busy || !confirmed || !review || review.owner_note !== note.trim() ||
        review.request_limit !== requests || review.token_limit !== tokens) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ goal: Draft; task_id: null; continued: false }>("backend_goal_action", {
        id: goalId, action: "create_successor", requestLimit: requests, tokenLimit: tokens,
        ownerNote: note.trim(), proposalSha256: review.review_sha256,
      });
      const draft = result.goal;
      if (!draft || draft.id === goalId || draft.state !== "draft" || draft.paid_authorized !== false ||
          draft.workforce_id || draft.workforce_revision || result.task_id !== null || result.continued !== false ||
          draft.request_budget.limit_count !== requests || draft.request_budget.used !== 0 ||
          draft.token_budget.limit_count !== tokens || draft.token_budget.reserved !== 0 ||
          draft.acceptance_criteria.length !== review.remaining.length ||
          !draft.acceptance_criteria.every((c, i) => c.text === review.remaining[i].criterion)) throw new Error();
      onCreated(draft); reset(); setNote(""); setNotice(`Draft ${draft.id} created. Review and start it separately. The source remains paused.`);
    } catch { reset(); setNotice("Creation was not confirmed. Refresh the goal list before retrying; duplicate drafts are blocked."); }
    finally { setBusy(false); }
  }
  return <details className="candidate">
    <summary>Prepare a successor draft</summary>
    <p>For a stopped goal whose direct retries or allowance are exhausted. Review prior effects first. The source stays paused.
      The draft copies remaining criteria and dependencies between them. Accepted prerequisites stay in the source.
      Paid authorisation, Workforce, checks and custom instructions are not carried over.</p>
    <fieldset disabled={!connected || busy}><legend>New draft allowance</legend>
      <label>Request limit<input type="number" min={1} max={100} value={requests} onChange={e => { setRequests(Number(e.target.value)); reset(); }} /></label>
      <label>Token limit<input type="number" min={100} max={10000000} value={tokens} onChange={e => { setTokens(Number(e.target.value)); reset(); }} /></label>
      <label>What did you check about previous effects?<textarea maxLength={500} value={note} onChange={e => { setNote(e.target.value); reset(); }} /></label>
      <button type="button" disabled={!valid} onClick={() => void preview()}>Preview successor draft</button>
      {review && <section aria-label="Reviewed successor draft">
        <h5>Objective</h5><p>{review.objective}</p><h5>Remaining criteria</h5>
        <ol>{review.remaining.map(s => <li key={s.step_id}>{s.criterion}<small> · {s.depends_on.length - s.source_prerequisites.length} prerequisites retained in draft</small>
          {s.source_prerequisites.length > 0 && <ul>{s.source_prerequisites.map(p => <li key={p.step_id}>
            Source milestone {p.milestone} · {p.criterion} · result <code>{p.result_sha256.slice(0, 12)}</code>
            {" "}· dependency stays in source; review its evidence before starting the draft.
          </li>)}</ul>}</li>)}</ol>
        <p>New limits {review.request_limit} requests and {review.token_limit} tokens. Previous usage stays with the source.</p>
        <p>Review note: {review.owner_note}</p>
        <label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
          I reviewed the remaining work and checked for previous effects.</label>
        <button type="button" disabled={!confirmed} onClick={() => void create()}>Create draft without starting</button>
        <button type="button" onClick={reset}>Discard preview</button>
      </section>}
    </fieldset><p role="status">{notice}</p>
  </details>;
}
