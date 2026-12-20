import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Evidence = { settled_tasks: number; failed_tasks: number; rating_count: number; average_user_rating: number | null;
  sampled_task_ids_sha256: string; rating_corrections_sha256?: string };
type Review = { proposal_id: string; source_revision: string; applied_revision: string; previous_evidence: Evidence;
  current_evidence: Evidence; signal_still_qualifies: boolean; review_sha256: string; restored_revision?: string };

export function WorkforceMonitorRebaseline({ proposalId, sourceRevision, appliedRevision, rolledBack = false, onSaved }: {
  proposalId: string; sourceRevision: string; appliedRevision: string; rolledBack?: boolean; onSaved: () => void;
}) {
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
  function evidence(e: Evidence) {
    return !!e && Number.isSafeInteger(e.settled_tasks) && e.settled_tasks > 0 && e.settled_tasks <= 500 &&
      Number.isSafeInteger(e.failed_tasks) && e.failed_tasks >= 0 && e.failed_tasks <= e.settled_tasks &&
      Number.isSafeInteger(e.rating_count) && e.rating_count >= 0 && e.rating_count <= e.settled_tasks &&
      (e.average_user_rating === null || Number.isFinite(e.average_user_rating) && e.average_user_rating >= 1 && e.average_user_rating <= 5) &&
      hash(e.sampled_task_ids_sha256) && (e.rating_corrections_sha256 === undefined || hash(e.rating_corrections_sha256));
  }
  async function inspect() {
    if (busy) return;
    setBusy(true); setReview(undefined); setConfirmed(false); setNotice("");
    try {
      const result = await invoke<{ review: Review; recorded: boolean; policy_changed: boolean }>("backend_workforce_monitor_rebaseline", { id: proposalId });
      const r = result?.review;
      if (!r || result.recorded !== false || result.policy_changed !== false || r.proposal_id !== proposalId ||
          r.source_revision !== sourceRevision || r.applied_revision !== appliedRevision || !hash(r.review_sha256) ||
          (rolledBack ? !hash(r.restored_revision) : r.restored_revision !== undefined) ||
          typeof r.signal_still_qualifies !== "boolean" || !evidence(r.previous_evidence) || !evidence(r.current_evidence) ||
          r.previous_evidence.sampled_task_ids_sha256 !== r.current_evidence.sampled_task_ids_sha256) throw new Error();
      setReview(r);
    } catch { setNotice("No eligible rating-only change on the original cohort could be verified. The saved approval remains unchanged."); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!review || !confirmed || busy) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ review: Review; recorded: boolean; policy_changed: boolean }>("backend_workforce_monitor_rebaseline", {
        id: proposalId, reviewSha256: review.review_sha256, confirmed: true,
      });
      if (result.recorded !== true || result.policy_changed !== false || result.review?.review_sha256 !== review.review_sha256) throw new Error();
      setReview(undefined); setConfirmed(false); onSaved();
    } catch { setReview(undefined); setConfirmed(false); setNotice("The evidence changed or could not be saved. Review it again."); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Review corrected monitoring baseline">
    <h5>Review corrected monitoring baseline</h5>
    <p className="muted">A rating correction can invalidate monitoring. Review the same original cohort before using corrected observations. The original approval and instruction remain unchanged.</p>
    <button type="button" disabled={busy} onClick={() => void inspect()}>Inspect corrected baseline</button>
    {review && <>
      <p>Source revision <code>{review.source_revision}</code> · applied revision <code>{review.applied_revision}</code></p>
      {review.restored_revision && <p>Recorded restored revision <code>{review.restored_revision}</code></p>}
      <p>Original cohort <code>{review.current_evidence.sampled_task_ids_sha256}</code></p>
      <table><thead><tr><th>Measure</th><th>Previous</th><th>Corrected</th></tr></thead><tbody>
        {([ ["Settled", "settled_tasks"], ["Failed", "failed_tasks"], ["Rated", "rating_count"], ["Average owner rating", "average_user_rating"] ] as const)
          .map(([label, key]) => <tr key={key}><th>{label}</th><td>{review.previous_evidence[key] ?? "Unavailable"}</td><td>{review.current_evidence[key] ?? "Unavailable"}</td></tr>)}
      </tbody></table>
      <p>{review.signal_still_qualifies ? "The original signal still qualifies." : "The original signal no longer qualifies with the corrected ratings."}</p>
      <p className="muted">This changes observational monitoring only. It does not approve, apply or roll back an instruction.</p>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e => setConfirmed(e.target.checked)} /> I reviewed this exact corrected baseline.</label>
      <button type="button" disabled={busy || !confirmed} onClick={() => void save()}>Record monitoring baseline</button>
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setConfirmed(false); }}>Cancel review</button>
    </>}
    <p role="status">{notice}</p>
  </section>;
}
