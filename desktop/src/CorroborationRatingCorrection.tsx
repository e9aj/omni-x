import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Pair = { baseline: number; candidate: number };
type Review = { review_sha256: string; previous_ratings: Pair; ratings: Pair; reason: string; corrections: number };
const sides = ["baseline", "candidate"] as const;

export function CorroborationRatingCorrection({ proposalId, current, onRecorded }: {
  proposalId: string; current: Pair; onRecorded: () => Promise<void>;
}) {
  const [ratings, setRatings] = useState<Pair>(current);
  const [reason, setReason] = useState("");
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setNotice("");
    try { await action(); }
    catch { setReview(undefined); setConfirmed(false); setNotice("The rating evidence changed. Review it again."); }
    finally { setBusy(false); }
  }
  async function preview() {
    const r = await invoke<{ review: Review }>("backend_workforce_trial", { id: proposalId,
      body: { action: "corroboration_rating_correction_preview", ratings, reason } });
    if (!/^[a-f0-9]{64}$/.test(r.review.review_sha256)) throw new Error();
    setReview(r.review); setConfirmed(false);
  }
  async function save() {
    if (!review || !confirmed) return;
    const r = await invoke<{ recorded: boolean }>("backend_workforce_trial", { id: proposalId,
      body: { action: "corroboration_rating_correction_save", ratings: review.ratings, reason: review.reason,
        review_sha256: review.review_sha256, confirmed: true } });
    if (!r.recorded) throw new Error();
    setReview(undefined); setConfirmed(false); setReason("");
    await onRecorded();
  }
  function resetReview() { setReview(undefined); setConfirmed(false); }
  return <section aria-label="Correct second-case ratings">
    <h6>Correct recorded ratings</h6>
    <p>The original ratings remain in history. A correction requires a reason and a separate review.</p>
    {sides.map(side => <label key={side}>{side} rating <select value={ratings[side]} disabled={busy} onChange={e => {
      setRatings(old => ({ ...old, [side]: Number(e.target.value) })); resetReview();
    }}>{[1, 2, 3, 4, 5].map(n => <option key={n} value={n}>{n}</option>)}</select></label>)}
    <label>Non-sensitive reason <textarea maxLength={500} value={reason} disabled={busy} onChange={e => {
      setReason(e.target.value); resetReview();
    }} /></label>
    <button type="button" disabled={busy || reason.trim().length < 20 || sides.every(s => ratings[s] === current[s])}
      onClick={() => void run(preview)}>Preview correction</button>
    {review && <div>
      <p>{sides.map(s => `${s}: ${review.previous_ratings[s]} → ${review.ratings[s]}`).join(" · ")}</p>
      <p>{review.reason}</p>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e => setConfirmed(e.target.checked)} />
        I reviewed this correction against the exact saved results.</label>
      <button type="button" disabled={busy || !confirmed} onClick={() => void run(save)}>Record correction</button>
      <button type="button" disabled={busy} onClick={resetReview}>Cancel correction</button>
    </div>}
    <p role="status">{notice}</p>
  </section>;
}
