import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Correction = { previous_rating: number; rating: number; reason: "entry_error" | "new_evidence" | "criterion_misread";
  manual_approval_revoked: boolean; created: number };
type Review = { id: string; rating: number; updated: number; state: string;
  rating_corrections?: { entries: Correction[]; truncated: boolean } };

export function LearningRatingCorrection({ review, connected, onSaved }: {
  review: Review; connected: boolean; onSaved: () => Promise<void>;
}) {
  const [rating, setRating] = useState(review.rating);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function save() {
    if (busy || !connected || rating === review.rating || !reason) return;
    setBusy(true); setNotice("");
    try {
      const response = await invoke<{ review: Review }>("backend_learning_correct_rating", {
        id: review.id, rating, expectedUpdated: review.updated, reason,
      });
      if (response?.review?.id !== review.id || response.review.rating !== rating || response.review.updated <= review.updated) {
        throw new Error("The saved correction could not be confirmed. Reload learning history.");
      }
      setReason(""); setNotice("Rating corrected. Any earlier approval requires fresh review.");
      await onSaved();
    } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  }
  return <details><summary>Correct rating</summary>
    <p className="muted">A correction preserves feedback and records the previous rating. Earlier approvals may require fresh review.</p>
    <label>Corrected rating<select value={rating} disabled={busy} onChange={(event) => setRating(Number(event.target.value))}>
      {[1, 2, 3, 4, 5].map((value) => <option key={value} value={value}>{value}/5</option>)}
    </select></label>
    <label>Reason<select value={reason} disabled={busy} onChange={(event) => setReason(event.target.value)}>
      <option value="">Choose a reason</option><option value="entry_error">Entry error</option>
      <option value="new_evidence">New evidence</option><option value="criterion_misread">Criterion misread</option>
    </select></label>
    <button type="button" disabled={!connected || busy || !reason || rating === review.rating} onClick={() => void save()}>Save rating correction</button>
    {notice && <p role="status">{notice}</p>}
    {review.rating_corrections?.entries.length ? <div><h5>Recent rating corrections</h5><ul>
      {review.rating_corrections.entries.map((entry, index) => <li key={`${entry.created}:${index}`}>
        {entry.previous_rating}/5 → {entry.rating}/5 · {entry.reason.replaceAll("_", " ")} · {new Date(entry.created * 1000).toLocaleString()}
        {entry.manual_approval_revoked ? " · manual approval revoked" : ""}
      </li>)}</ul>{review.rating_corrections.truncated && <p>Earlier corrections are retained in the local audit history.</p>}</div> : null}
  </details>;
}
