import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Evidence = { settled_tasks: number; failed_tasks: number; rating_count: number; average_user_rating: number | null;
  average_duration_seconds: number | null; average_provider_reported_tokens: number | null };
type Review = { proposal_id: string; workforce_id: string; source_revision: string; rejection_event_id: number;
  previous_evidence: Evidence; current_evidence: Evidence; previous_evidence_sha256: string;
  current_evidence_sha256: string; instruction_sha256: string; review_sha256: string };

export function WorkforceReconsideration({ proposalId, onReopened }: { proposalId: string; onReopened: () => void }) {
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
  const evidence = (e: Evidence) => !!e && Number.isSafeInteger(e.settled_tasks) && e.settled_tasks > 0 &&
    e.settled_tasks <= 500 && Number.isSafeInteger(e.failed_tasks) && e.failed_tasks >= 0 && e.failed_tasks <= e.settled_tasks &&
    Number.isSafeInteger(e.rating_count) && e.rating_count >= 0 && e.rating_count <= e.settled_tasks &&
    (e.average_user_rating === null || Number.isFinite(e.average_user_rating) && e.average_user_rating >= 1 && e.average_user_rating <= 5) &&
    [e.average_duration_seconds, e.average_provider_reported_tokens].every(v => v === null || Number.isFinite(v) && v >= 0);
  async function inspect() {
    if (busy) return;
    setBusy(true); setReview(undefined); setConfirmed(false); setNotice("");
    try {
      const p = await invoke<{ review: Review; reopened: boolean; policy_changed: boolean }>("backend_workforce_reconsider", { id: proposalId });
      const r = p?.review;
      if (!r || p.reopened !== false || p.policy_changed !== false || r.proposal_id !== proposalId ||
          !hash(r.source_revision) || !hash(r.previous_evidence_sha256) || !hash(r.current_evidence_sha256) ||
          !hash(r.instruction_sha256) || !hash(r.review_sha256) || !Number.isSafeInteger(r.rejection_event_id) ||
          r.rejection_event_id < 1 || !evidence(r.previous_evidence) || !evidence(r.current_evidence) ||
          r.current_evidence.settled_tasks <= r.previous_evidence.settled_tasks) throw new Error();
      setReview(r);
    } catch { setNotice("No qualifying new evidence for this exact insufficient-evidence rejection is available."); }
    finally { setBusy(false); }
  }
  async function reopen() {
    if (!review || !confirmed || busy) return;
    setBusy(true); setNotice("");
    try {
      const p = await invoke<{ review: Review; reopened: boolean; policy_changed: boolean }>("backend_workforce_reconsider", {
        id: proposalId, reviewSha256: review.review_sha256, confirmed: true,
      });
      if (!p?.reopened || p.policy_changed !== false || p.review?.review_sha256 !== review.review_sha256) throw new Error();
      setReview(undefined); setConfirmed(false); onReopened();
    } catch {
      setReview(undefined); setConfirmed(false);
      setNotice("Reconsideration could not be confirmed. Refresh the proposal and review the evidence again.");
    } finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Reconsider rejected proposal">
    <h5>Reconsider insufficient evidence</h5>
    <p className="muted">A rejection can return to pending only when additional settled outcomes qualify on the same saved revision. Approval and application remain separate.</p>
    <button type="button" disabled={busy} onClick={() => void inspect()}>Review new evidence</button>
    {review && <>
      <p>Source revision <code>{review.source_revision}</code> · rejection event {review.rejection_event_id}</p>
      <table><thead><tr><th>Measure</th><th>Rejected evidence</th><th>Current evidence</th></tr></thead><tbody>
        {([["Settled", "settled_tasks"], ["Failed", "failed_tasks"], ["Rated", "rating_count"],
          ["Average rating", "average_user_rating"], ["Average duration (s)", "average_duration_seconds"],
          ["Average provider tokens", "average_provider_reported_tokens"]] as const).map(([label, field]) =>
          <tr key={field}><th>{label}</th><td>{review.previous_evidence[field] ?? "Unavailable"}</td><td>{review.current_evidence[field] ?? "Unavailable"}</td></tr>)}
      </tbody></table>
      <p>New evidence SHA-256 <code>{review.current_evidence_sha256}</code></p>
      <p className="muted">These outcomes are observational. Reopening grants no permission and changes no instructions.</p>
      <label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> I reviewed this evidence and want to reopen the proposal.</label>
      <button type="button" disabled={busy || !confirmed} onClick={() => void reopen()}>Reopen for separate approval</button>
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setConfirmed(false); }}>Cancel review</button>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
