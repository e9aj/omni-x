import type { OutcomeCohort, WorkforceOutcomeReview } from "./workforce-outcome-review";

export function WorkforceOutcomeReviewView({ review }: { review: WorkforceOutcomeReview }) {
  function cohort(title: string, sample: OutcomeCohort | null) {
    return <section aria-label={title}><h5>{title}</h5>{!sample ? <p className="muted">No matching current sample is available.</p> : <>
      <p>{sample.sample_count} sampled task(s) · cohort SHA-256 <code>{sample.sample_sha256}</code></p>
      {sample.sample_truncated && <p>Sample limit reached. Older tasks may be omitted.</p>}
      <ul>{sample.entries.map((entry) => <li key={entry.task_id}><code>{entry.task_id}</code> · {entry.state} · {entry.attempts} attempt(s) ·
        {entry.duration_seconds ?? "unavailable"} s · owner rating {entry.owner_rating ?? "unavailable"} · provider tokens {entry.provider_reported_tokens ?? "unavailable"}
      </li>)}</ul>
      {sample.entries_truncated && <p className="muted">Showing the first 20 sampled tasks.</p>}
    </>}</section>;
  }
  return <div><h4>Observed task outcomes</h4>
    <p className="muted">Local metadata only. The baseline must still match the saved evidence. Task mix and provider conditions may differ between revisions.</p>
    {cohort("Saved baseline cohort", review.baseline)}
    {cohort("Applied revision follow-up", review.follow_up)}
  </div>;
}
