import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireOutcomePage, type OutcomeCohort, type OutcomePage, type WorkforceOutcomeReview } from "./workforce-outcome-review";

function OutcomeCohortView({ title, cohort, sample, review }: { title: string; cohort: OutcomePage["cohort"];
  sample: OutcomeCohort | null; review: WorkforceOutcomeReview }) {
  const [page, setPage] = useState<OutcomePage | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function load(offset: number) {
    if (!sample || busy) return;
    setBusy(true); setError("");
    try {
      const value = await invoke<unknown>("backend_workforce_outcome_page", {
        id: review.proposal_id, cohort, offset, sha256: sample.review_sha256,
      });
      setPage(requireOutcomePage(value, review, cohort, offset));
    } catch { setError("This outcome sample changed or is unavailable. Reload the proposal comparison before reviewing more."); }
    finally { setBusy(false); }
  }
  const offset = page?.offset ?? 0;
  return <section aria-label={title}><h5>{title}</h5>{!sample ? <p className="muted">No matching current sample is available.</p> : <>
    <p>{sample.sample_count} sampled task(s) · cohort SHA-256 <code>{sample.sample_sha256}</code></p>
    {sample.sample_truncated && <p>Sample limit reached. Older tasks may be omitted.</p>}
    <ul>{(page?.entries ?? sample.entries).map((entry) => <li key={entry.task_id}><code>{entry.task_id}</code> · {entry.state} · {entry.attempts} attempt(s) ·
      {entry.duration_seconds ?? "unavailable"} s · owner rating {entry.owner_rating ?? "unavailable"} · provider tokens {entry.provider_reported_tokens ?? "unavailable"}
    </li>)}</ul>
    {sample.entries_truncated && <div><p role="status">Showing {offset + 1}–{Math.min(offset + 20, sample.sample_count)} of {sample.sample_count} sampled tasks.</p>
      <button type="button" disabled={busy || offset === 0} onClick={() => void load(offset - 20)}>Previous outcomes</button>
      <button type="button" disabled={busy || offset + 20 >= sample.sample_count} onClick={() => void load(offset + 20)}>Next outcomes</button></div>}
    {error && <p role="alert">{error}</p>}
  </>}</section>;
}

export function WorkforceOutcomeReviewView({ review }: { review: WorkforceOutcomeReview }) {
  return <div><h4>Observed task outcomes</h4>
    <p className="muted">Local metadata only. The baseline must still match the saved evidence. Task mix and provider conditions may differ between revisions.</p>
    <OutcomeCohortView key={`${review.proposal_id}:baseline:${review.baseline?.review_sha256}`} title="Saved baseline cohort" cohort="baseline" sample={review.baseline} review={review} />
    <OutcomeCohortView key={`${review.proposal_id}:follow_up:${review.follow_up?.review_sha256}`} title="Applied revision follow-up" cohort="follow_up" sample={review.follow_up} review={review} />
  </div>;
}
