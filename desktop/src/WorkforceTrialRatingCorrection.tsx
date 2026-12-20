import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { WorkforceTrialResultDifference } from "./WorkforceTrialResultDifference";

type Ratings = { baseline: number; candidate: number };
type Review = { proposal_id: string; trial_id: string; snapshot_sha256: string; previous_ratings: Ratings;
  ratings: Ratings; reason: string; review_sha256: string };
const hash = (v: unknown): v is string => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);

export function WorkforceTrialRatingCorrection({ proposalId, trialId, onRecorded }: {
  proposalId: string; trialId: string; onRecorded: () => Promise<void>;
}) {
  const [results, setResults] = useState<{ snapshot: string; results: Record<keyof Ratings, string>; ratings: Ratings }>();
  const [ratings, setRatings] = useState<Ratings>({ baseline: 0, candidate: 0 });
  const [reason, setReason] = useState("");
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const request = <T,>(body: Record<string, unknown>) => invoke<T>("backend_workforce_trial", { id: proposalId, body });
  async function inspect() {
    if (busy) return;
    setBusy(true); setReview(undefined); setConfirmed(false); setNotice("");
    try {
      const r = await request<{ snapshot_sha256: string; summary: { trial_id: string; ratings: { ratings: Ratings } | null };
        results: Record<keyof Ratings, string> }>({ action: "review" });
      if (r.summary.trial_id !== trialId || !r.summary.ratings || !hash(r.snapshot_sha256) ||
          typeof r.results.baseline !== "string" || typeof r.results.candidate !== "string") throw new Error();
      setResults({ snapshot: r.snapshot_sha256, results: r.results, ratings: r.summary.ratings.ratings });
      setRatings(r.summary.ratings.ratings); setReason("");
    } catch { setResults(undefined); setNotice("The saved trial could not be reviewed. Refresh its status."); }
    finally { setBusy(false); }
  }
  async function preview() {
    if (!results || busy || reason.trim().length < 20) return;
    setBusy(true); setReview(undefined); setConfirmed(false); setNotice("");
    try {
      const { review: r } = await request<{ review: Review }>({ action: "rating_correction_preview", ratings, reason: reason.trim() });
      if (r.proposal_id !== proposalId || r.trial_id !== trialId || r.snapshot_sha256 !== results.snapshot ||
          !hash(r.review_sha256) || r.previous_ratings.baseline !== results.ratings.baseline ||
          r.previous_ratings.candidate !== results.ratings.candidate ||
          r.ratings.baseline !== ratings.baseline || r.ratings.candidate !== ratings.candidate || r.reason !== reason.trim()) throw new Error();
      setReview(r);
    } catch { setNotice("The trial or its ratings changed. Reload the results before correcting them."); setResults(undefined); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!review || !confirmed || busy || reason.trim() !== review.reason || ratings.baseline !== review.ratings.baseline ||
        ratings.candidate !== review.ratings.candidate) return;
    setBusy(true); setNotice("");
    try {
      const r = await request<{ recorded: boolean; policy_changed: boolean }>({ action: "rating_correction_save", ratings,
        reason: reason.trim(), review_sha256: review.review_sha256, confirmed: true });
      if (r.recorded !== true || r.policy_changed !== false) throw new Error();
      setResults(undefined); setReview(undefined); setConfirmed(false); setReason("");
      await onRecorded(); setNotice("Rating correction recorded. The original rating remains in history. Approval remains separate.");
    } catch { setReview(undefined); setConfirmed(false); setResults(undefined); setNotice("Correction outcome is unconfirmed. Refresh the trial before retrying."); }
    finally { setBusy(false); }
  }
  function invalidate() { setReview(undefined); setConfirmed(false); setNotice(""); }
  return <details className="candidate"><summary>Correct recorded trial ratings</summary>
    <p>Review the saved results and append a correction to your quality ratings. No requests run and no instruction or permission changes.</p>
    <button type="button" disabled={busy} onClick={() => void inspect()}>Load rated results</button>
    {results && <fieldset disabled={busy}><legend>Reviewed trial results</legend>
      <WorkforceTrialResultDifference source={results.results.baseline} proposed={results.results.candidate} />
      {(["baseline", "candidate"] as const).map(side => <div key={side}><h5>{side} · current rating {results.ratings[side]}/5</h5>
        <pre>{results.results[side]}</pre><label>Corrected {side} rating<select value={ratings[side]} onChange={e => {
          setRatings(old => ({ ...old, [side]: Number(e.target.value) })); invalidate();
        }}>{[1, 2, 3, 4, 5].map(n => <option key={n} value={n}>{n}</option>)}</select></label></div>)}
      <label>Reason for correction<textarea maxLength={500} value={reason} onChange={e => { setReason(e.target.value); invalidate(); }} /></label>
      <p className="muted">Use a non-sensitive reason. The correction is retained with the original rating.</p>
      <button type="button" disabled={reason.trim().length < 20 || (ratings.baseline === results.ratings.baseline && ratings.candidate === results.ratings.candidate)}
        onClick={() => void preview()}>Preview rating correction</button>
      {review && <section><p>Source {review.previous_ratings.baseline} → {review.ratings.baseline} · proposed {review.previous_ratings.candidate} → {review.ratings.candidate}</p>
        <p>Reason: {review.reason}</p><label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> I reviewed this exact correction.</label>
        <button type="button" disabled={!confirmed} onClick={() => void save()}>Record correction only</button></section>}
    </fieldset>}
    <p role="status">{notice}</p>
  </details>;
}
