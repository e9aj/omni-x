import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Source = { step_index: number; step_id: string; job_id: string; result_sha256: string; evidence: string };
type Snapshot = { goal_id: string; step_index: number; step_id: string; job_id: string; result_sha256: string;
  sources: Source[]; existing_evidence: string | null; snapshot_sha256: string; note?: string; review_sha256?: string };
type Page = { goal_id: string; step_id: string; job_id: string; result_sha256: string; offset: number;
  total_characters: number; text: string; next_offset: number | null };
const hash = (value: unknown): value is string => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const id = (value: unknown): value is string => typeof value === "string" && /^[a-f0-9-]{36}$/.test(value);

function ResultPages({ goalId, stepId, jobId, digest, title, onReady }: {
  goalId: string; stepId: string; jobId: string; digest: string; title: string; onReady: () => void;
}) {
  const [page, setPage] = useState<Page | null>(null);
  const [through, setThrough] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function load(offset: number) {
    if (busy) return;
    setBusy(true); setError("");
    try {
      const p = await invoke<Page>("backend_goal_result_review", { id: goalId, stepId, jobId, offset, expectedSha256: digest });
      if (p.goal_id !== goalId || p.step_id !== stepId || p.job_id !== jobId || p.result_sha256 !== digest || p.offset !== offset ||
          typeof p.text !== "string" || !p.text || !Number.isSafeInteger(p.total_characters) || p.total_characters <= offset ||
          p.next_offset !== null && (!Number.isSafeInteger(p.next_offset) || p.next_offset <= offset || p.next_offset >= p.total_characters)) throw new Error("Result page changed.");
      setPage(p);
      const end = offset <= through ? Math.max(through, p.next_offset ?? p.total_characters) : through;
      setThrough(end);
      if (end >= p.total_characters) onReady();
    } catch (err) { setError(String(err)); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label={title}>
    <h5>{title}</h5><p>Result <code>{digest}</code></p>
    {!page ? <button type="button" disabled={busy} onClick={() => void load(0)}>Load result for review</button> : <>
      <p>Presented {through} of {page.total_characters} characters.</p>
      <textarea aria-label={`${title} result`} readOnly rows={6} value={page.text} />
      <button type="button" disabled={busy || page.offset === 0} onClick={() => void load(Math.max(0, page.offset - 4000))}>Previous page</button>
      <button type="button" disabled={busy || page.next_offset === null} onClick={() => { if (page.next_offset !== null) void load(page.next_offset); }}>Next page</button>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

export default function GoalEvidenceImpactReview({ goalId, stepId, jobId, index, disabled, onSaved }: {
  goalId: string; stepId: string; jobId: string; index: number; disabled: boolean; onSaved: (goal: unknown) => void;
}) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [inspection, setInspection] = useState(0);
  const [ready, setReady] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [review, setReview] = useState<Snapshot | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const base = { goal_id: goalId, step_id: stepId, job_id: jobId, step_index: index };
  function valid(value: Snapshot) {
    return value.goal_id === goalId && value.step_id === stepId && value.job_id === jobId && value.step_index === index &&
      hash(value.result_sha256) && hash(value.snapshot_sha256) && Array.isArray(value.sources) && value.sources.length > 0 &&
      value.sources.length <= 9 && value.sources.every((s) => id(s.step_id) && id(s.job_id) && hash(s.result_sha256) &&
        Number.isSafeInteger(s.step_index) && s.step_index >= 0 && s.step_index < index && typeof s.evidence === "string" && s.evidence.length <= 2000);
  }
  async function request(action: "inspect" | "preview" | "save") {
    if (disabled || busy || action !== "inspect" && (!snapshot || ready.length !== snapshot.sources.length + 1 || note.trim().length < 20) ||
        action === "save" && (!review?.review_sha256 || !confirmed)) return;
    setBusy(true); setNotice("");
    try {
      const body = { action, ...base, ...(action !== "inspect" && snapshot ? { snapshot_sha256: snapshot.snapshot_sha256, note: note.trim() } : {}),
        ...(action === "save" ? { review_sha256: review?.review_sha256, confirmed: true } : {}) };
      if (action === "save") {
        const result = await invoke<{ goal: { id: string; state: string }; continued: boolean }>("backend_goal_dependency_impact", { requestBody: body });
        if (result.goal.id !== goalId || !["paused", "completed"].includes(result.goal.state) || result.continued !== false) throw new Error("Save was not confirmed. Reload the goal.");
        onSaved(result.goal); setNotice("Impact reviewed. Existing evidence was preserved; no task was started.");
      } else {
        const value = await invoke<Snapshot>("backend_goal_dependency_impact", { requestBody: body });
        if (!valid(value) || action === "preview" && (value.snapshot_sha256 !== snapshot?.snapshot_sha256 || value.note !== note.trim() || !hash(value.review_sha256))) throw new Error("Invalid impact review.");
        if (action === "inspect") { setSnapshot(value); setInspection((n) => n + 1); setReady([]); setNote(""); setReview(null); setConfirmed(false); }
        else setReview(value);
      }
    } catch (error) { setReview(null); setConfirmed(false); setNotice(String(error)); }
    finally { setBusy(false); }
  }
  const mark = (key: string) => setReady((items) => items.includes(key) ? items : [...items, key]);
  return <details className="candidate"><summary>Review upstream impact · milestone {index + 1}</summary>
    <p>Earlier evidence changed after this result was produced. Review each corrected source and this result before reaffirming its use. Existing evidence and automatic checks remain unchanged.</p>
    <fieldset disabled={disabled || busy}><legend>Dependency impact review</legend>
      <button type="button" onClick={() => void request("inspect")}>Inspect current impact</button>
      {snapshot && <>
        {snapshot.sources.map((s) => <div key={s.step_id}><p>Milestone {s.step_index + 1} owner evidence: {s.evidence}</p>
          <ResultPages key={`${inspection}:${s.step_id}:${s.result_sha256}`} goalId={goalId} stepId={s.step_id} jobId={s.job_id} digest={s.result_sha256}
            title={`Corrected milestone ${s.step_index + 1}`} onReady={() => mark(s.step_id)} /></div>)}
        {snapshot.existing_evidence && <p>Existing owner evidence: {snapshot.existing_evidence}</p>}
        <ResultPages key={`${inspection}:${stepId}:${snapshot.result_sha256}`} goalId={goalId} stepId={stepId} jobId={jobId} digest={snapshot.result_sha256}
          title={`Affected milestone ${index + 1}`} onReady={() => mark(stepId)} />
        <label>Owner impact assessment<textarea maxLength={2000} value={note} onChange={(event) => { setNote(event.target.value); setReview(null); setConfirmed(false); }} /></label>
        <button type="button" disabled={ready.length !== snapshot.sources.length + 1 || note.trim().length < 20} onClick={() => void request("preview")}>Preview impact decision</button>
        {review && <section aria-label="Exact impact decision"><p>{review.note}</p>
          <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I reviewed the corrected sources and affected result. Retain the existing result and evidence.</label>
          <button type="button" disabled={!confirmed} onClick={() => void request("save")}>Save impact review without resuming</button>
        </section>}
      </>}
    </fieldset>{notice && <p role="status">{notice}</p>}
  </details>;
}
