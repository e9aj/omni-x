import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireOutcomePage, type CandidateComparison, type OutcomeCohort, type OutcomePage, type WorkforceOutcomeReview } from "./workforce-outcome-review";
import { WorkforceAppliedMonitor, WorkforceRestoredMonitor } from "./WorkforceAppliedMonitor";
import { WorkforceMatchedEvidence } from "./WorkforceMatchedEvidence";
import { WorkforceReconsideration } from "./WorkforceReconsideration";
import { WorkforceRestoredDecision } from "./WorkforceRestoredDecision";
import { WorkforceMonitorRebaseline } from "./WorkforceMonitorRebaseline";
import { WorkforceTrial } from "./WorkforceTrial";
import { WorkforceComparisonCoverage } from "./WorkforceComparisonCoverage";

function HistoricalCandidateReview({ comparison: c, proposalId, sourceRevision }: {
  comparison: CandidateComparison; proposalId: string; sourceRevision: string;
}) {
  const explanations: Record<Exclude<CandidateComparison["status"], "observational">, string> = {
    not_applicable: "This proposal has already been decided or applied. Use the revision outcomes below where available.",
    stale_baseline: "The source revision or its saved evidence changed. Refresh the proposal before comparing.",
    unverifiable_history: "The saved team history could not be verified within the local review limit.",
    no_historical_candidate: "No earlier saved team matches the complete proposed definition. Candidate quality, time and tokens are unknown until genuine outcomes exist.",
    no_candidate_outcomes: "A matching historical team exists, but it has no settled outcomes for this specialist.",
  };
  const show = (value: number | null, suffix = "") => value === null ? "unavailable" : `${value}${suffix}`;
  return <section aria-label="Historical candidate comparison"><h5>Historical candidate comparison</h5>
    {c.status !== "observational" ? <p>{explanations[c.status]}</p> : c.baseline && c.candidate && c.deltas && <>
      <p>Latest equivalent saved team revision <code>{c.candidate_revision}</code> · sample <code>{c.candidate.sample_sha256}</code></p>
      <p>The complete saved definition matches the proposal except for the internal revision token. The overall figures below include different provider conditions and task mixes. They do not establish causation.</p>
      {c.candidate.sample_truncated && <p>Only the latest 100 candidate tasks are included.</p>}
      <table><thead><tr><th>Measure</th><th>Source</th><th>Historical candidate</th><th>Change</th></tr></thead><tbody>
        <tr><th>Failed / settled</th><td>{c.baseline.failed_tasks}/{c.baseline.settled_tasks}</td><td>{c.candidate.failed_tasks}/{c.candidate.settled_tasks}</td><td>{show(c.deltas.failure_rate === null ? null : Math.round(c.deltas.failure_rate * 10000) / 100, " percentage points")}</td></tr>
        <tr><th>Owner rating / 5</th><td>{show(c.baseline.average_user_rating)} ({c.baseline.rating_count})</td><td>{show(c.candidate.average_user_rating)} ({c.candidate.rating_count})</td><td>{show(c.deltas.owner_rating)}</td></tr>
        <tr><th>Duration</th><td>{show(c.baseline.average_duration_seconds, " s")} ({c.baseline.duration_samples})</td><td>{show(c.candidate.average_duration_seconds, " s")} ({c.candidate.duration_samples})</td><td>{show(c.deltas.duration_seconds, " s")}</td></tr>
        <tr><th>Provider tokens per task</th><td>{show(c.baseline.average_provider_reported_tokens)} ({c.baseline.provider_reported_token_samples})</td><td>{show(c.candidate.average_provider_reported_tokens)} ({c.candidate.provider_reported_token_samples})</td><td>{show(c.deltas.provider_tokens)}</td></tr>
      </tbody></table>
      <p>Changes require at least three observations per side. Token changes also require complete provider-reported usage on one identical provider/model route. No trial was run.</p>
      {c.matched && <section aria-label="Matched historical outcomes">
        <h5>Matched historical outcomes</h5>
        <p>Matches exact verified assignments, recorded provider/model, specialist tool scope and requested model. Unrecognised prompts, missing usage or scope, external connections and mixed routes are excluded. Matching does not establish equivalent outcomes.</p>
        {c.matched.status === "unavailable" ? <p>The saved source sample changed or could not be verified.</p> :
          <p>{c.matched.matched_per_side} matched task(s) per side · {c.matched.baseline_excluded} source and {c.matched.candidate_excluded} candidate tasks excluded.</p>}
        {c.matched.status === "insufficient" && <WorkforceComparisonCoverage matched={c.matched} left="Source" right="Candidate" />}
        {c.matched.status === "matched" && c.matched.baseline && c.matched.candidate && c.matched.deltas ? <>
          <p>Matched sample <code>{c.matched.sample_sha256}</code></p>
          <table><thead><tr><th>Measure</th><th>Source</th><th>Candidate</th><th>Change</th></tr></thead><tbody>
            <tr><th>Failed / settled</th><td>{c.matched.baseline.failed_tasks}/{c.matched.matched_per_side}</td><td>{c.matched.candidate.failed_tasks}/{c.matched.matched_per_side}</td><td>{show(c.matched.deltas.failure_rate === null ? null : Math.round(c.matched.deltas.failure_rate * 10000) / 100, " percentage points")}</td></tr>
            <tr><th>Owner rating</th><td>{show(c.matched.baseline.average_user_rating)} ({c.matched.baseline.rating_count})</td><td>{show(c.matched.candidate.average_user_rating)} ({c.matched.candidate.rating_count})</td><td>{show(c.matched.deltas.owner_rating)}</td></tr>
            <tr><th>Duration</th><td>{show(c.matched.baseline.average_duration_seconds, " s")}</td><td>{show(c.matched.candidate.average_duration_seconds, " s")}</td><td>{show(c.matched.deltas.duration_seconds, " s")}</td></tr>
            <tr><th>Provider tokens</th><td>{show(c.matched.baseline.average_provider_reported_tokens)}</td><td>{show(c.matched.candidate.average_provider_reported_tokens)}</td><td>{show(c.matched.deltas.provider_tokens)}</td></tr>
          </tbody></table>
        </> : <p>At least three matched tasks per side are required for a comparison.</p>}
      </section>}
      {c.matched?.status === "matched" && c.candidate_revision && <WorkforceMatchedEvidence
        key={`candidate:${proposalId}:${c.matched.review_sha256}`} proposalId={proposalId}
        comparison="candidate" leftRevision={sourceRevision} rightRevision={c.candidate_revision} matched={c.matched} />}
    </>}
    {c.status === "no_candidate_outcomes" && <p>Historical revision <code>{c.candidate_revision}</code></p>}
  </section>;
}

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

export function WorkforceOutcomeReviewView({ review, sourceRevision, canReconsider, onReopened }: {
  review: WorkforceOutcomeReview; sourceRevision: string; canReconsider: boolean; onReopened: () => void;
}) {
  return <div><h4>Observed task outcomes</h4>
    <p className="muted">Local metadata only. The baseline must still match the saved evidence. Task mix and provider conditions may differ between revisions.</p>
    <HistoricalCandidateReview comparison={review.candidate_comparison} proposalId={review.proposal_id} sourceRevision={sourceRevision} />
    <WorkforceTrial key={review.proposal_id} proposalId={review.proposal_id} onApproved={onReopened} />
    {review.monitor_rebaseline && <p role="note">Monitoring baseline reviewed in event {review.monitor_rebaseline.event_id} ·
      {review.monitor_rebaseline.current ? " current" : " superseded by newer evidence"}. Original approval evidence remains preserved.
      {!review.monitor_rebaseline.signal_still_qualifies && " The original signal no longer qualifies."}</p>}
    {canReconsider && <WorkforceReconsideration proposalId={review.proposal_id} onReopened={onReopened} />}
    {review.applied_monitor?.status === "unverifiable" && review.applied_revision &&
      <WorkforceMonitorRebaseline proposalId={review.proposal_id} sourceRevision={sourceRevision}
        appliedRevision={review.applied_revision} rolledBack={!!review.restored_monitor} onSaved={onReopened} />}
    {review.applied_monitor && <WorkforceAppliedMonitor monitor={review.applied_monitor} proposalId={review.proposal_id} />}
    {review.applied_monitor?.status === "observational" && review.applied_monitor.matched?.status === "matched" &&
      review.applied_monitor.source_revision && review.applied_monitor.revision && <WorkforceMatchedEvidence
        key={`applied:${review.proposal_id}:${review.applied_monitor.matched.review_sha256}`}
        proposalId={review.proposal_id} comparison="applied" leftRevision={review.applied_monitor.source_revision}
        rightRevision={review.applied_monitor.revision} matched={review.applied_monitor.matched} />}
    {review.restored_monitor && <WorkforceRestoredMonitor monitor={review.restored_monitor} />}
    {review.restored_monitor?.status === "observational" && review.restored_monitor.applied_revision &&
      review.restored_monitor.restored_revision && <WorkforceRestoredDecision
        key={`restored-decision:${review.proposal_id}:${review.restored_monitor.restored_revision}`}
        proposalId={review.proposal_id} applied={review.restored_monitor.applied_revision} restored={review.restored_monitor.restored_revision} />}
    {review.restored_monitor?.status === "observational" && review.restored_monitor.matched?.status === "matched" &&
      review.restored_monitor.applied_revision && review.restored_monitor.restored_revision && <WorkforceMatchedEvidence
        key={`restored:${review.proposal_id}:${review.restored_monitor.matched.review_sha256}`}
        proposalId={review.proposal_id} comparison="restored" leftRevision={review.restored_monitor.applied_revision}
        rightRevision={review.restored_monitor.restored_revision} matched={review.restored_monitor.matched} />}
    <OutcomeCohortView key={`${review.proposal_id}:baseline:${review.baseline?.review_sha256}`} title="Saved baseline cohort" cohort="baseline" sample={review.baseline} review={review} />
    <OutcomeCohortView key={`${review.proposal_id}:follow_up:${review.follow_up?.review_sha256}`} title="Applied revision follow-up" cohort="follow_up" sample={review.follow_up} review={review} />
  </div>;
}
